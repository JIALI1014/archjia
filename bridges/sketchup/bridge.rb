# ArchJIA native SketchUp bridge. Protocol: archjia.bridge/1.
# SDK calls run only in the UI timer. Loading this file does not start a server.
require 'json'
require 'socket'
require 'thread'
require 'digest'
require 'timeout'
require 'securerandom'

module ArchJIA
  module SketchUpBridge
    PROTOCOL = 'archjia.bridge/1'.freeze
    VERSION = '0.3.3'.freeze
    MAX_FRAME = 1_048_576
    MAX_REPLY = 16_777_216
    READ_METHODS = %w[bridge_status get_document_info get_scene_info get_selection extract_model workbench_status].freeze
    WRITE_METHODS = %w[create_box transform_entity set_material delete_entity export_scene capture_view run_script workbench_open workbench_freeze workbench_preview workbench_apply workbench_cancel workbench_submit workbench_canvas_open].freeze
    class Fault < StandardError
      attr_reader :code
      def initialize(code, message)
        @code = code
        super(message)
      end
    end

    class << self
      def running?
        @running == true
      end

      def configuration_path
        @config_path
      end

      def fail!(code, message)
        raise Fault.new(code, message)
      end

      def monotonic
        Process.clock_gettime(Process::CLOCK_MONOTONIC)
      end

      def secure_equal(a, b)
        return false unless a.is_a?(String) && b.is_a?(String) && a.bytesize == b.bytesize
        a.bytes.zip(b.bytes).reduce(0) { |sum, (x, y)| sum | (x ^ y) } == 0
      end

      def absolute_path?(path)
        path.is_a?(String) && !path.include?("\0") && (path.match?(/\A[A-Za-z]:[\\\/]/) || path.start_with?('/'))
      end

      def real_key(path)
        resolved = File.realpath(path).tr('\\', '/')
        RUBY_PLATFORM.match?(/mswin|mingw/i) ? resolved.downcase : resolved
      end

      def start(config_path)
        started = false
        fail!('ALREADY_RUNNING', 'This process already has an ArchJIA listener') if @running
        fail!('CONFIG_PATH', 'Configuration path must be absolute') unless absolute_path?(config_path)
        config = JSON.parse(File.read(config_path, encoding: 'UTF-8').sub(/\A\uFEFF/, ''))
        fail!('PROTOCOL', 'Unsupported configuration protocol') unless config['protocol'] == PROTOCOL
        endpoint = config.fetch('endpoints').fetch('sketchup')
        fail!('LOCALHOST_ONLY', 'Bridge listens only on IPv4 loopback') unless endpoint['host'] == '127.0.0.1'
        port = endpoint.fetch('port')
        fail!('CONFIG_PORT', 'Invalid listen port') unless port.is_a?(Integer) && port.between?(1024, 65_535)
        token = File.read(config.fetch('token_file'), encoding: 'UTF-8').strip
        fail!('CONFIG_TOKEN', 'A private 64 hex character token is required') unless token.match?(/\A[0-9a-fA-F]{64}\z/)
        roots = config.fetch('script_roots').map { |root| real_key(root) }
        fail!('CONFIG_ROOTS', 'At least one owned script root is required') if roots.empty?
        server = TCPServer.new('127.0.0.1', port)
        @token, @roots, @config_path = token, roots, File.expand_path(config_path)
        @server, @ui_thread, @port = server, Thread.current, port
        @inbound, @sockets = SizedQueue.new(32), SizedQueue.new(16)
        @seen, @running = {}, true
        started = true
        install_document_observer
        # Fixed worker count bounds thread/socket use. Workers never call the SDK.
        @workers = 4.times.map do
          Thread.new do
            loop do
              socket = @sockets.pop
              break unless socket
              serve_socket(socket)
            end
          end
        end
        @acceptor = Thread.new do
          while @running
            socket = @server.accept
            begin
              @sockets.push(socket, true)
            rescue ThreadError
              socket.close
            end
          end
        rescue IOError, SystemCallError
          # stop closes the listener to release accept.
        end
        @timer = UI.start_timer(0.03, true) { pump }
        {'protocol' => PROTOCOL, 'version' => VERSION, 'port' => @port, 'process_id' => Process.pid}
      rescue Exception
        stop if started
        server.close if server && !server.closed?
        raise
      end

      def stop
        @running = false
        clear_document_observers
        UI.stop_timer(@timer) if @timer
        @server.close if @server && !@server.closed?
        @workers&.each { |worker| worker.kill }
        @acceptor&.kill
        if @sockets
          loop do
            socket = @sockets.pop(true)
            socket.close rescue nil
          rescue ThreadError
            break
          end
        end
        @timer = nil
        true
      end

      def envelope(id, result = nil, error = nil)
        value = {'protocol' => PROTOCOL, 'request_id' => id, 'ok' => error.nil?}
        error ? value.merge('error' => error) : value.merge('result' => result)
      end

      def fault_response(id, error)
        code = error.is_a?(Fault) ? error.code : 'INTERNAL_ERROR'
        envelope(id, nil, {'code' => code, 'message' => error.message.to_s[0, 2000]})
      end

      def authenticate(request)
        fail!('REQUEST', 'Request must be an object') unless request.is_a?(Hash)
        fail!('PROTOCOL', 'Unsupported request protocol') unless request['protocol'] == PROTOCOL
        id = request['request_id']
        fail!('REQUEST_ID', 'Request ID must be a UUID or safe unique string') unless id.is_a?(String) && id.match?(/\A[A-Za-z0-9_-]{16,100}\z/)
        fail!('UNAUTHORIZED', 'Bridge authentication failed') unless secure_equal(request['token'], @token)
        fail!('METHOD', 'Unknown bridge method') unless (READ_METHODS + WRITE_METHODS).include?(request['method'])
        fail!('PARAMS', 'params must be an object') unless request.fetch('params', {}).is_a?(Hash)
        true
      end

      def read_frame(socket)
        buffer = ''.b
        deadline = monotonic + 5.0
        loop do
          remaining = deadline - monotonic
          fail!('READ_TIMEOUT', 'No complete request within five seconds') unless remaining > 0 && IO.select([socket], nil, nil, remaining)
          chunk = socket.readpartial([4096, MAX_FRAME + 1 - buffer.bytesize].min)
          buffer << chunk
          fail!('FRAME_LIMIT', 'Request exceeds the one MiB frame limit') if buffer.bytesize > MAX_FRAME
          if (newline = buffer.index("\n"))
            fail!('FRAME', 'Exactly one request is accepted per connection') unless buffer.byteslice(newline + 1..-1).to_s.strip.empty?
            return JSON.parse(buffer.byteslice(0, newline).force_encoding('UTF-8'))
          end
        end
      rescue EOFError
        fail!('FRAME', 'Connection ended without a complete request')
      rescue JSON::ParserError, EncodingError
        fail!('JSON', 'Request is not valid UTF-8 JSON')
      end

      def serve_socket(socket)
        request = nil
        request = read_frame(socket)
        authenticate(request)
        seconds = request.fetch('params', {}).fetch('timeout_seconds', 60)
        seconds = seconds.is_a?(Numeric) ? [[seconds.to_f, 1].max, 300].min : 60
        deadline = monotonic + seconds
        reply = SizedQueue.new(1)
        begin
          @inbound.push([request, deadline, reply], true)
        rescue ThreadError
          fail!('BUSY', 'The UI request queue is full')
        end
        response = nil
        loop do
          begin
            response = reply.pop(true)
            break
          rescue ThreadError
            fail!('RESPONSE_TIMEOUT', 'Outcome may be unknown; never automatically replay a write') if monotonic >= deadline
            sleep(0.01)
          end
        end
        write_response(socket, response)
      rescue StandardError => error
        write_response(socket, fault_response(request.is_a?(Hash) ? request['request_id'] : nil, error)) rescue nil
      ensure
        socket.close rescue nil
      end

      def write_response(socket, response)
        data = JSON.generate(response) + "\n"
        fail!('REPLY_LIMIT', 'Response exceeds the sixteen MiB limit') if data.bytesize > MAX_REPLY
        # A slow client must not keep a fixed worker forever.
        Timeout.timeout(5) { socket.write(data) }
      end

      def pump
        fail!('MAIN_THREAD', 'SDK dispatcher must run on the UI thread') unless Thread.current == @ui_thread
        # SketchUp's native idle loop can retain Ruby's GVL between short UI
        # callbacks. Explicitly let socket threads accept/parse first; otherwise
        # a live listener may stop answering once startup Ruby work finishes.
        # These threads only handle transport. All SDK dispatch stays below.
        Thread.pass
        4.times do
          begin
            request, deadline, reply = @inbound.pop(true)
          rescue ThreadError
            break
          end
          begin
            fail!('EXPIRED', 'Request expired before SDK dispatch; it was not executed') if monotonic >= deadline
            result = dispatch(request)
            response = envelope(request['request_id'], result)
          rescue Exception => error
            # SyntaxError is not a StandardError; it must be an explicit failure.
            response = fault_response(request['request_id'], error)
          end
          reply.push(response, true) rescue nil
        end
        # Allow workers to write replies before returning to the native loop.
        Thread.pass
      end

      # Model#guid is renewed after editing and saving. It identifies a saved
      # revision, not the open document session (SketchUp's official API).
      def normalized_document_path(model)
        path = model.path.to_s
        return '' if path.empty?
        path = File.expand_path(path).tr('\\', '/')
        RUBY_PLATFORM.match?(/mswin|mingw/i) ? path.downcase : path
      end

      def install_document_observer
        return @identity_observer if @identity_observer
        fail!('IDENTITY_OBSERVER_UNAVAILABLE', 'SketchUp application lifecycle observation is required') unless defined?(Sketchup::AppObserver) && Sketchup.respond_to?(:add_observer)
        @document_sessions ||= {}.compare_by_identity
        observer = Class.new(Sketchup::AppObserver) do
          def expectsStartupModelNotifications; true; end
          def onNewModel(model); ArchJIA::SketchUpBridge.reset_document_session(model); end
          def onOpenModel(model); ArchJIA::SketchUpBridge.reset_document_session(model); end
          def onActivateModel(model); ArchJIA::SketchUpBridge.document_session(model); end
          # Present in SketchUp 2027+. Earlier hosts ignore this callback;
          # onNewModel/onOpenModel still invalidate reused wrappers on reopen.
          def onCloseModel(model); ArchJIA::SketchUpBridge.forget_document_session(model); end
        end.new
        fail!('IDENTITY_OBSERVER_UNAVAILABLE', 'SketchUp rejected the application observer') unless Sketchup.add_observer(observer)
        @identity_observer = observer
      end

      def forget_document_session(model)
        record = @document_sessions && @document_sessions.delete(model)
        model.remove_observer(record['observer']) if record && model.respond_to?(:remove_observer)
        nil
      end

      def reset_document_session(model)
        forget_document_session(model)
        document_session(model)
        nil
      end

      def document_session(model)
        install_document_observer
        record = @document_sessions[model]
        path = normalized_document_path(model)
        unless record
          fail!('IDENTITY_OBSERVER_UNAVAILABLE', 'SketchUp model-save observation is required') unless defined?(Sketchup::ModelObserver) && model.respond_to?(:add_observer)
          observer = Class.new(Sketchup::ModelObserver) do
            def onSaveModel(model); ArchJIA::SketchUpBridge.document_session(model); end
            def onPostSaveModel(model); ArchJIA::SketchUpBridge.document_session(model); end
            def onDeleteModel(model); ArchJIA::SketchUpBridge.forget_document_session(model); end
          end.new
          fail!('IDENTITY_OBSERVER_UNAVAILABLE', 'SketchUp rejected the model observer') unless model.add_observer(observer)
          # Identity hash retains the Model wrapper while it is bound, so Ruby
          # object_id recycling cannot accidentally adopt another document.
          record = {'nonce' => SecureRandom.hex(32), 'path' => path, 'observer' => observer}
          @document_sessions[model] = record
        end
        if record['path'] != path
          # Save As A -> B -> A must not revive the stale A binding. Save
          # callbacks capture both transitions even between bridge requests.
          record['nonce'] = SecureRandom.hex(32)
          record['path'] = path
        end
        record
      end

      def clear_document_observers
        if @document_sessions
          @document_sessions.keys.each { |model| forget_document_session(model) rescue nil }
          @document_sessions = nil
        end
        Sketchup.remove_observer(@identity_observer) if @identity_observer && Sketchup.respond_to?(:remove_observer)
        @identity_observer = nil
      end

      def document_key(model)
        record = document_session(model)
        Digest::SHA256.hexdigest([Process.pid, model.object_id, record['nonce'], record['path']].join("\0"))
      end

      def assert_binding(request, model)
        params = request.fetch('params', {})
        fail!('CONFIRMATION_REQUIRED', 'confirmed must be JSON true') unless params['confirmed'] == true
        expected = request['expected']
        fail!('BINDING_REQUIRED', 'Exact process_id and document_key are required') unless expected.is_a?(Hash)
        fail!('DOCUMENT_CHANGED', 'Active document or process changed before dispatch') unless expected['process_id'] == Process.pid && secure_equal(expected['document_key'], document_key(model))
        fail!('EDIT_CONTEXT', 'Close the active group/component edit context first') unless model.active_path.nil? || model.active_path.empty?
      end

      def dispatch(request)
        fail!('MAIN_THREAD', 'SDK dispatcher must run on the UI thread') unless Thread.current == @ui_thread
        authenticate(request)
        id = request['request_id']
        fail!('REQUEST_REPLAY', 'This request ID was already used; no execution was repeated') if @seen.key?(id)
        fail!('SESSION_LIMIT', 'Restart the bridge after ten thousand requests') if @seen.size >= 10_000
        @seen[id] = true
        method, params = request['method'], request.fetch('params', {})
        model = Sketchup.active_model
        fail!('DOCUMENT_UNAVAILABLE', 'SketchUp has no active model') unless model
        assert_binding(request, model) if WRITE_METHODS.include?(method)
        if method.start_with?('workbench_')
          require_relative 'workbench'
          return ArchJIA::LocalWorkbench.handle(method, params)
        end
        case method
        when 'bridge_status'
          document_info(model).merge('host' => 'sketchup', 'protocol' => PROTOCOL, 'version' => VERSION,
            'host_version' => Sketchup.version.to_s, 'port' => @port, 'connected' => true)
        when 'get_document_info' then document_info(model)
        when 'get_scene_info' then scene_info(model)
        when 'get_selection' then {'entities' => model.selection.map { |entity| entity_info(entity) }, 'count' => model.selection.length}
        when 'extract_model' then extract_model(model, params)
        when 'create_box' then create_box(model, params)
        when 'transform_entity' then transform_entity(model, params)
        when 'set_material' then set_material(model, params)
        when 'delete_entity' then delete_entity(model, params)
        when 'export_scene' then export_scene(model, params)
        when 'capture_view' then capture_view(model, params)
        when 'run_script' then run_script(params)
        end
      end

      def document_info(model)
        path_count = model.active_path ? model.active_path.length : 0
        {'process_id' => Process.pid, 'document_key' => document_key(model), 'document_object_id' => model.object_id,
         'title' => model.title.to_s, 'path' => model.path.to_s, 'modified' => model.modified?,
         'document_key_scheme' => 'archjia-sketchup-open-session/2', 'model_guid' => model.guid.to_s,
         'active_edit_path_count' => path_count, 'geometry_export_ready' => path_count == 0,
         'top_level_entity_count' => model.entities.length}
      end

      def mm_point(point)
        point.to_a.map { |value| value.to_f * 25.4 }
      end

      def entity_info(entity)
        value = {'entity_id' => entity.persistent_id, 'persistent_id' => entity.persistent_id, 'type' => entity.typename}
        value['name'] = entity.name.to_s if entity.respond_to?(:name)
        value['tag'] = entity.layer.name.to_s if entity.respond_to?(:layer)
        value['locked'] = entity.locked? if entity.respond_to?(:locked?)
        value['hidden'] = entity.hidden? if entity.respond_to?(:hidden?)
        if entity.respond_to?(:bounds) && entity.bounds.valid?
          value['bounds_mm'] = {'min' => mm_point(entity.bounds.min), 'max' => mm_point(entity.bounds.max)}
        end
        value
      end

      def scene_info(model)
        camera = model.active_view.camera
        camera_value = {'eye_mm' => mm_point(camera.eye), 'target_mm' => mm_point(camera.target),
                        'up' => camera.up.to_a, 'perspective' => camera.perspective?}
        camera_value['fov_degrees'] = camera.fov if camera.perspective?
        camera_value['height_mm'] = camera.height.to_f * 25.4 unless camera.perspective?
        types = Hash.new(0)
        model.entities.each { |entity| types[entity.typename] += 1 }
        unit_names = {0 => 'inches', 1 => 'feet', 2 => 'mm', 3 => 'cm', 4 => 'm', 5 => 'yards'}
        document_info(model).merge('length_unit' => unit_names[model.options['UnitsOptions']['LengthUnit']] || 'unknown',
          'top_level_entity_types' => types, 'selection_count' => model.selection.length,
          'tags' => model.layers.map { |layer| layer.name.to_s },
          'materials' => model.materials.map { |material| {'name' => material.name, 'color' => material.color.to_a, 'opacity' => material.alpha} },
          'scenes' => model.pages.map { |page| page.name.to_s },
          'selected_scene' => model.pages.selected_page&.name, 'camera' => camera_value)
      end

      def vector(value, label, positive = false)
        unless value.is_a?(Array) && value.length == 3 && value.all? { |n| n.is_a?(Numeric) && n.finite? && n.abs <= 10_000_000 && (!positive || n > 0) }
          fail!('ARGUMENTS', "#{label} must be a finite, bounded three-vector")
        end
        value.map(&:to_f)
      end

      def text(value, label, max = 200)
        fail!('ARGUMENTS', "Invalid #{label}") unless value.is_a?(String) && !value.empty? && value.length <= max && !value.include?("\0")
        value
      end

      def operation(model, title)
        model.start_operation(title, true)
        result = yield
        model.commit_operation
        result
      rescue Exception
        model.abort_operation
        raise
      end

      def create_box(model, params)
        name = text(params['name'], 'name')
        position = vector(params['position_mm'], 'position_mm').map { |n| n / 25.4 }
        x, y, z = vector(params['dimensions_mm'], 'dimensions_mm', true).map { |n| n / 25.4 }
        tag = params['tag'] ? text(params['tag'], 'tag') : nil
        operation(model, 'ArchJIA create box') do
          group = model.entities.add_group
          group.name = name
          face = group.entities.add_face([0, 0, 0], [x, 0, 0], [x, y, 0], [0, y, 0])
          fail!('GEOMETRY', 'SketchUp rejected the box footprint') unless face
          face.reverse! if face.normal.z < 0
          face.pushpull(z)
          group.transformation = Geom::Transformation.translation(position)
          group.layer = model.layers[tag] || model.layers.add(tag) if tag
          fail!('GEOMETRY', 'Created box is not a manifold solid') unless group.manifold?
          entity_info(group).merge('volume_mm3' => group.volume * (25.4 ** 3))
        end
      end

      def top_entity(model, id)
        fail!('ARGUMENTS', 'entity_id must be a positive integer') unless id.is_a?(Integer) && id > 0
        entity = model.entities.find { |candidate| candidate.persistent_id == id }
        fail!('ENTITY_NOT_FOUND', 'No top-level entity has that persistent ID') unless entity && entity.valid?
        fail!('ENTITY_LOCKED', 'The entity is locked') if entity.respond_to?(:locked?) && entity.locked?
        entity
      end

      def transform_entity(model, params)
        entity = top_entity(model, params['entity_id'])
        fail!('ENTITY_TYPE', 'Transform supports only top-level groups and components') unless entity.is_a?(Sketchup::Group) || entity.is_a?(Sketchup::ComponentInstance)
        fail!('ARGUMENTS', 'Provide at least one transformation') unless %w[translation_mm rotation_deg scale].any? { |key| params.key?(key) }
        translation = vector(params.fetch('translation_mm', [0, 0, 0]), 'translation_mm').map { |n| n / 25.4 }
        rotation = vector(params.fetch('rotation_deg', [0, 0, 0]), 'rotation_deg')
        scale = vector(params.fetch('scale', [1, 1, 1]), 'scale', true)
        centre = entity.bounds.center
        transform = Geom::Transformation.scaling(centre, *scale)
        [[1, 0, 0], [0, 1, 0], [0, 0, 1]].zip(rotation).each do |axis, degrees|
          transform = Geom::Transformation.rotation(centre, axis, degrees * Math::PI / 180.0) * transform
        end
        transform = Geom::Transformation.translation(translation) * transform
        operation(model, 'ArchJIA transform entity') do
          entity.transform!(transform)
          entity_info(entity)
        end
      end

      def set_material(model, params)
        entity = top_entity(model, params['entity_id'])
        fail!('ENTITY_TYPE', 'This entity cannot receive a material') unless entity.respond_to?(:material=)
        name, color = text(params['material_name'], 'material_name'), params['color']
        fail!('ARGUMENTS', 'color must be #RRGGBB') unless color.is_a?(String) && color.match?(/\A#[0-9a-fA-F]{6}\z/)
        opacity = params.fetch('opacity', 1)
        fail!('ARGUMENTS', 'opacity must be between zero and one') unless opacity.is_a?(Numeric) && opacity.finite? && opacity.between?(0, 1)
        # Recolouring an existing material also changes unrelated entities. Refuse that implicit write.
        material = model.materials[name]
        rgb = color.delete_prefix('#').scan(/../).map { |part| part.to_i(16) }
        if material && (material.color.to_a.first(3) != rgb || (material.alpha - opacity).abs > 1e-8)
          fail!('MATERIAL_CONFLICT', 'Choose a new material name to avoid recolouring existing entities')
        end
        operation(model, 'ArchJIA set material') do
          unless material
            material = model.materials.add(name)
            material.color = Sketchup::Color.new(*rgb)
            material.alpha = opacity
          end
          entity.material = material
          entity_info(entity).merge('material_name' => name)
        end
      end

      def delete_entity(model, params)
        entity = top_entity(model, params['entity_id'])
        operation(model, 'ArchJIA delete entity') do
          id = entity.persistent_id
          entity.erase!
          {'entity_id' => id, 'deleted' => !entity.valid?}
        end
      end

      def new_output(path, extension = nil)
        fail!('OUTPUT_PATH', 'Output must be an absolute local path') unless absolute_path?(path)
        fail!('OUTPUT_PATH', 'UNC/network output paths are unsupported') if path.start_with?('\\\\', '//')
        fail!('OUTPUT_EXISTS', 'Refusing to overwrite an existing output') if File.exist?(path)
        fail!('OUTPUT_PATH', 'Unexpected output extension') if extension && File.extname(path).downcase != extension
        fail!('OUTPUT_PATH', 'Output parent directory must already exist') unless File.directory?(File.dirname(path))
        File.expand_path(path)
      end

      def export_scene(model, params)
        path = new_output(params['output_path'])
        extension = File.extname(path).downcase
        fail!('OUTPUT_PATH', 'Unsupported local export extension') unless %w[.skp .dae .obj .stl .dxf .dwg .fbx .3ds .kmz .ifc].include?(extension)
        if extension == '.skp'
          fail!('HOST_API_UNAVAILABLE', 'This SketchUp version has no save_copy API') unless model.respond_to?(:save_copy)
          succeeded = model.save_copy(path)
        else
          succeeded = model.export(path, show_summary: false)
        end
        fail!('EXPORT_FAILED', 'SketchUp did not confirm a nonempty exported file') unless succeeded && File.file?(path) && File.size(path) > 0
        {'output_path' => path, 'bytes' => File.size(path), 'sha256' => Digest::SHA256.file(path).hexdigest}
      end

      def camera_copy(camera)
        copy = Sketchup::Camera.new(camera.eye, camera.target, camera.up, camera.perspective?)
        copy.aspect_ratio = camera.aspect_ratio
        if camera.perspective?
          copy.image_width = camera.image_width if camera.respond_to?(:image_width)
          copy.fov = camera.fov
        else
          copy.height = camera.height
        end
        if camera.respond_to?(:is_2d?) && camera.is_2d?
          fail!('CAMERA_UNSUPPORTED', 'Use the current view for a two-point/match-photo camera')
        end
        copy
      end

      def capture_view(model, params)
        path = new_output(params['output_path'], '.png')
        direction = params.fetch('view', 'current')
        fail!('ARGUMENTS', 'Unknown capture view') unless %w[current front right top axon].include?(direction)
        width, height = params.fetch('width', 2000), params.fetch('height', 1600)
        fail!('ARGUMENTS', 'Image dimensions must be integers between 320 and 4096') unless [width, height].all? { |n| n.is_a?(Integer) && n.between?(320, 4096) }
        view, saved_page, saved_camera = model.active_view, model.pages.selected_page, nil
        if direction != 'current'
          saved_camera = camera_copy(view.camera)
          bounds = model.bounds
          centre = bounds.valid? ? bounds.center : Geom::Point3d.new(0, 0, 0)
          extent = bounds.valid? ? [bounds.diagonal, 1.0].max : 1.0
          offset, up = {'front' => [[0, -1, 0], [0, 0, 1]], 'right' => [[1, 0, 0], [0, 0, 1]],
                        'top' => [[0, 0, 1], [0, 1, 0]], 'axon' => [[1, -1, 1], [0, 0, 1]]}.fetch(direction)
          distance = extent * 2 / Math.sqrt(offset.map { |component| component * component }.sum)
          eye = Geom::Point3d.new(centre.x + offset[0] * distance, centre.y + offset[1] * distance, centre.z + offset[2] * distance)
          camera = Sketchup::Camera.new(eye, centre, up, false)
          ratio = width.to_f / height
          camera.aspect_ratio = ratio
          if bounds.valid?
            points = (0..7).map { |index| bounds.corner(index) - centre }
            xs = points.map { |point| point.dot(camera.xaxis) }
            ys = points.map { |point| point.dot(camera.yaxis) }
            camera.height = [ys.max - ys.min, (xs.max - xs.min) / ratio, 1.0].max * 1.10
          else
            camera.height = 10.0
          end
          view.camera = camera
        end
        view.refresh
        succeeded = view.write_image(filename: path, width: width, height: height, antialias: true, transparent: false)
        fail!('CAPTURE_FAILED', 'SketchUp did not write the PNG') unless succeeded && File.file?(path) && File.size(path) > 24
        header = File.binread(path, 24)
        fail!('CAPTURE_FAILED', 'Capture dimensions or PNG signature differ') unless header.byteslice(0, 8) == "\x89PNG\r\n\x1a\n".b && header.byteslice(16, 8).unpack('NN') == [width, height]
        {'output_path' => path, 'width' => width, 'height' => height, 'bytes' => File.size(path), 'sha256' => Digest::SHA256.file(path).hexdigest}
      ensure
        if saved_camera
          model.pages.selected_page = saved_page if model.pages.selected_page != saved_page
          view.camera = saved_camera
          view.refresh
        end
      end

      def verified_script(params)
        path = params['script_path']
        fail!('SCRIPT_PATH', 'Script must be an absolute local Ruby path') unless absolute_path?(path) && File.extname(path).downcase == '.rb'
        resolved = real_key(path)
        fail!('SCRIPT_ROOT', 'Script is outside configured owned roots') unless @roots.any? { |root| resolved.start_with?(root.sub(/\/+\z/, '') + '/') }
        fail!('SCRIPT_LIMIT', 'Script exceeds the four MiB size limit') if File.size(path) > 4_194_304
        source = File.binread(path)
        expected = params['sha256']
        fail!('SCRIPT_HASH', 'Script SHA-256 does not match reviewed bytes') unless expected.is_a?(String) && secure_equal(expected.downcase, Digest::SHA256.hexdigest(source))
        source = source.force_encoding('UTF-8')
        fail!('SCRIPT_ENCODING', 'Script must be valid UTF-8') unless source.valid_encoding?
        first = source.sub(/\A\uFEFF/, '').lines.first.to_s.strip
        fail!('SCRIPT_HEADER', 'Required header is # Generated by ArchJIA') unless first == '# Generated by ArchJIA'
        [File.expand_path(path), source]
      rescue Errno::ENOENT, Errno::EACCES
        fail!('SCRIPT_PATH', 'Script path is unavailable')
      end

      def run_script(params)
        path, source = verified_script(params)
        begin
          result = eval(source, TOPLEVEL_BINDING, path, 1)
        rescue Exception => error
          fail!(error.is_a?(SyntaxError) ? 'SCRIPT_SYNTAX' : 'SCRIPT_RUNTIME', "#{error.class}: #{error.message}")
        end
        # Real script receipts remain the authoritative detailed result.
        simple = [Hash, Array, String, Numeric, TrueClass, FalseClass, NilClass].any? { |klass| result.is_a?(klass) }
        value = simple ? (JSON.parse(JSON.generate(result)) rescue nil) : nil
        value = nil if JSON.generate(value).bytesize > 65_536
        {'executed' => true, 'script_path' => path, 'sha256' => params['sha256'].downcase, 'value' => value}
      end

      def extract_model(model, params)
        fail!('EDIT_CONTEXT', 'Close the active edit context before geometry extraction') unless model.active_path.nil? || model.active_path.empty?
        include_hidden = params.fetch('include_hidden', false)
        fail!('ARGUMENTS', 'include_hidden must be a boolean') unless include_hidden == true || include_hidden == false
        limit = params.fetch('max_entities', 100_000)
        fail!('ARGUMENTS', 'max_entities must be between one and 100000') unless limit.is_a?(Integer) && limit.between?(1, 100_000)
        faces, edges, visited = [], [], 0
        walk = nil
        walk = lambda do |entities, transform, chain, depth|
          fail!('GEOMETRY_DEPTH', 'Nested geometry exceeds 64 levels') if depth > 64
          entities.to_a.sort_by(&:persistent_id).each do |entity|
            visited += 1
            fail!('GEOMETRY_LIMIT', 'Geometry exceeds the requested entity limit; no partial snapshot returned') if visited > limit
            next if !include_hidden && entity.respond_to?(:hidden?) && entity.hidden?
            next if !include_hidden && entity.respond_to?(:layer) && !entity.layer.visible?
            source = (chain + [entity.persistent_id]).join('/')
            case entity
            when Sketchup::Face
              outer = entity.outer_loop
              faces << {'source_id' => source, 'outer_mm' => outer.vertices.map { |v| mm_point(v.position.transform(transform)) },
                        'holes_mm' => entity.loops.reject { |loop| loop == outer }.map { |loop| loop.vertices.map { |v| mm_point(v.position.transform(transform)) } }}
            when Sketchup::Edge
              edges << {'source_id' => source, 'start_mm' => mm_point(entity.start.position.transform(transform)), 'end_mm' => mm_point(entity.end.position.transform(transform))}
            when Sketchup::Group
              walk.call(entity.entities, transform * entity.transformation, chain + [entity.persistent_id], depth + 1)
            when Sketchup::ComponentInstance
              walk.call(entity.definition.entities, transform * entity.transformation, chain + [entity.persistent_id], depth + 1)
            end
          end
        end
        walk.call(model.entities, Geom::Transformation.new, [], 0)
        document_info(model).merge('schema_version' => 'archjia-snapshot/1', 'units' => 'mm',
          'coordinate_space' => 'world', 'visibility' => include_hidden ? 'all_entities' : 'visible_entities',
          'include_hidden' => include_hidden, 'faces' => faces, 'edges' => edges,
          'visited_entity_count' => visited)
      end
    end
  end
end
