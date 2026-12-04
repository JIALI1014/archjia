# ArchJIA bounded local-edit workbench for SketchUp 2023+.
# No network/model-provider code and no arbitrary script execution lives here.
require 'json'
require 'digest'
require 'securerandom'

module ArchJIA
  module LocalWorkbench
    SOURCE_PATH = File.expand_path(__FILE__).freeze
    SOURCE_SHA256 = Digest::SHA256.file(SOURCE_PATH).hexdigest.freeze
    VERSION = 'archjia-local-workbench/1'.freeze
    MAX_ENTITIES = 100_000
    MAX_PREVIEW_POINTS = 60_000
    class << self
      def fault(code, message)
        raise SketchUpBridge::Fault.new(code, message)
      end

      def model
        value = Sketchup.active_model
        fault('DOCUMENT_REQUIRED', 'Open the intended SketchUp document') unless value
        fault('EDIT_CONTEXT', 'Close the nested group/component editing context first') unless value.active_path.nil? || value.active_path.empty?
        value
      end

      def identity(value)
        {'process_id' => Process.pid, 'document_key' => SketchUpBridge.document_key(value)}
      end

      def digest(value)
        Digest::SHA256.hexdigest(JSON.generate(value))
      end

      def scalar(value)
        case value
        when NilClass, TrueClass, FalseClass, Integer then value
        when Numeric
          fault('FINGERPRINT_UNSUPPORTED', 'A model attribute contains a nonfinite number') unless value.finite?
          value.to_f
        when String
          fault('FINGERPRINT_UNSUPPORTED', 'A model attribute is not valid text') unless value.valid_encoding?
          value
        when Array then value.map { |v| scalar(v) }
        else
          if value.respond_to?(:to_a)
            [value.class.name, scalar(value.to_a)]
          else
            fault('FINGERPRINT_UNSUPPORTED', 'Unsupported native attribute value: ' + value.class.name)
          end
        end
      end

      def attributes(value)
        return [] unless value.respond_to?(:attribute_dictionaries) && value.attribute_dictionaries
        value.attribute_dictionaries.map do |dictionary|
          [dictionary.name, dictionary.map { |key, entry| [key, scalar(entry)] }.sort_by(&:first)]
        end.sort_by(&:first)
      end

      def material_key(material)
        material ? material.persistent_id.to_s : nil
      end

      def folder_path(layer)
        path, seen = [], []
        folder = layer.respond_to?(:folder) ? layer.folder : nil
        while folder
          key = folder.persistent_id.to_s
          fault('FINGERPRINT_UNSUPPORTED', 'Recursive tag folder hierarchy') if seen.include?(key)
          seen << key
          path << [key, folder.name.to_s, folder.visible?, attributes(folder)]
          folder = folder.respond_to?(:folder) ? folder.folder : nil
        end
        path
      end

      def face_uv(face)
        # Native UVQ records are read only for textured faces. The externally
        # stored texture file bytes and PBR shader resources are outside v1.
        textured = [face.material, face.back_material].any? { |material| material && material.texture }
        return nil unless textured
        helper = face.get_UVHelper(true, true)
        points = face.loops.flat_map { |loop| loop.vertices.map(&:position) }
        centre = Geom::Point3d.new(*3.times.map { |i| points.sum { |p| p.to_a[i] } / points.length })
        (points + [centre]).map { |point| [helper.get_front_UVQ(point).to_a, helper.get_back_UVQ(point).to_a] }
      rescue StandardError => error
        fault('FINGERPRINT_UNSUPPORTED', 'Cannot inspect native face UV mapping: ' + error.message.to_s)
      end

      def base_record(entity)
        [entity.persistent_id.to_s, entity.typename.to_s,
         entity.respond_to?(:name) ? entity.name.to_s : nil,
         entity.respond_to?(:hidden?) ? entity.hidden? : nil,
         entity.respond_to?(:locked?) ? entity.locked? : nil,
         entity.respond_to?(:layer) ? entity.layer.persistent_id.to_s : nil,
         entity.respond_to?(:material) ? material_key(entity.material) : nil,
         attributes(entity)]
      end

      def definition_id(value)
        value.persistent_id.to_s
      end

      def entities_record(entities, definitions, stack = [], depth = 0, counter = [0])
        fault('SCOPE_TOO_LARGE', 'Nested geometry exceeds 32 levels') if depth > 32
        entities.to_a.sort_by(&:persistent_id).map do |entity|
          counter[0] += 1
          fault('SCOPE_TOO_LARGE', 'Review a model with fewer than 100,000 native entities') if counter[0] > MAX_ENTITIES
          row = base_record(entity)
          case entity
          when Sketchup::Group, Sketchup::ComponentInstance
            definition = entity.definition
            key = definition_id(definition)
            fault('GEOMETRY_RECURSION', 'Recursive component definitions are not supported') if stack.include?(key)
            unless definitions.key?(key)
              definitions[key] = [definition.name.to_s, attributes(definition),
                entities_record(definition.entities, definitions, stack + [key], depth + 1, counter)]
            end
            row + [key, entity.transformation.to_a.map(&:to_f)]
          when Sketchup::Face
            row + [entity.loops.map { |loop| [loop.outer?, loop.vertices.map { |v| v.position.to_a.map(&:to_f) }] },
                   entity.normal.to_a.map(&:to_f), material_key(entity.back_material), face_uv(entity)]
          when Sketchup::Edge
            row + [entity.start.position.to_a.map(&:to_f), entity.end.position.to_a.map(&:to_f), entity.soft?, entity.smooth?]
          else
            # The protected region must not be reduced to bounding boxes. Add
            # exact recorders deliberately before accepting more native types.
            fault('FINGERPRINT_UNSUPPORTED', 'This first version cannot protect native entity type ' + entity.typename.to_s)
          end
        end
      end

      def snapshot(value)
        definitions = {}
        counter = [0]
        roots = entities_record(value.entities, definitions, [], 0, counter)
        value.definitions.to_a.sort_by(&:persistent_id).each do |definition|
          key = definition_id(definition)
          next if definitions.key?(key)
          definitions[key] = [definition.name.to_s, attributes(definition),
            entities_record(definition.entities, definitions, [key], 1, counter)]
        end
        materials = value.materials.map do |material|
          texture = material.texture
          [material.persistent_id.to_s, [material.name.to_s, material.color.to_a, material.alpha.to_f,
            texture ? [texture.filename.to_s, texture.width.to_f, texture.height.to_f] : nil, attributes(material)]]
        end.to_h
        layers = value.layers.map { |layer| [layer.persistent_id.to_s, layer.name.to_s, layer.visible?, attributes(layer), folder_path(layer)] }.sort
        {'roots' => roots.map { |row| [row[0], row] }.to_h,
         'definitions' => definitions, 'materials' => materials, 'layers' => layers,
         'model_attributes' => attributes(value), 'units' => value.options['UnitsOptions'].to_a.sort_by(&:first)}
      end

      def selected(value)
        roots = value.entities.to_a
        chosen = value.selection.to_a
        fault('SELECTION_REQUIRED', 'Select one or more complete top-level groups/components') if chosen.empty?
        fault('SCOPE_TOO_LARGE', 'Select at most 100 complete objects') if chosen.length > 100
        chosen.each do |entity|
          unless roots.include?(entity) && entity.valid? && (entity.is_a?(Sketchup::Group) || entity.is_a?(Sketchup::ComponentInstance))
            fault('WHOLE_OBJECTS_REQUIRED', 'Only complete top-level groups/component instances are supported')
          end
          fault('OBJECT_LOCKED', 'The selected object is locked') if entity.locked?
          if (entity.respond_to?(:glued_to) && entity.glued_to) ||
             (entity.definition.respond_to?(:behavior) && entity.definition.behavior.cuts_opening?)
            fault('ASSOCIATED_COMPONENT_UNSUPPORTED', 'Glued or opening-cutting components require an expanded associated editing scope')
          end
          fault('INVALID_BOUNDS', 'The selected object has no finite geometry bounds') unless entity.bounds.valid?
        end
        chosen.sort_by(&:persistent_id)
      end

      def clear_preview
        if @overlay && @preview_model
          @preview_model.overlays.remove(@overlay) rescue nil
          @preview_model.active_view.invalidate rescue nil
        end
        @overlay = @preview_model = nil
        nil
      end

      def freeze_scope
        value = model
        chosen = selected(value)
        before = snapshot(value)
        box = Geom::BoundingBox.new
        chosen.each { |entity| box.add(entity.bounds) }
        bounds_mm = {'min' => box.min.to_a.map { |n| n.to_f * 25.4 },
                     'max' => box.max.to_a.map { |n| n.to_f * 25.4 }}
        dimensions_mm = 3.times.map { |i| bounds_mm['max'][i] - bounds_mm['min'][i] }
        clear_preview
        @plan = nil
        @scope = {'scope_id' => SecureRandom.hex(16), 'model' => value, 'binding' => identity(value),
                  'ids' => chosen.map(&:persistent_id), 'objects' => chosen,
                  'before' => before, 'baseline_sha256' => digest(before),
                  'bounds_mm' => bounds_mm, 'dimensions_mm' => dimensions_mm,
                  'pivot' => box.center, 'pending_request' => nil}
        status
      end

      def assert_scope(params, compare_model = true)
        fault('SCOPE_REQUIRED', 'Freeze the intended selection first') unless @scope
        fault('SCOPE_CHANGED', 'The scope ID does not match the frozen selection') unless params['scope_id'] == @scope['scope_id']
        fault('SCOPE_REVIEW_REQUIRED', 'The previous native operation failed; inspect the document and freeze a new selection') if @scope['requires_refreeze']
        value = model
        fault('DOCUMENT_CHANGED', 'The active SketchUp document changed') unless value.equal?(@scope['model']) && identity(value) == @scope['binding']
        fault('MODEL_CHANGED', 'Geometry or protected attributes changed; freeze the selection again') if compare_model && digest(snapshot(value)) != @scope['baseline_sha256']
        value
      end

      def vector(value, key, positive = false)
        unless value.is_a?(Array) && value.length == 3 && value.all? { |n| n.is_a?(Numeric) && n.finite? && n.abs <= 1_000_000 && (!positive || (n > 0 && n <= 10)) }
          fault('ARGUMENTS', 'Invalid bounded three-vector: ' + key)
        end
        value.map(&:to_f)
      end

      def changes(value)
        fault('ARGUMENTS', 'Provide a typed changes object') unless value.is_a?(Hash) && !(value.keys - %w[translation_mm scale rotation_z_deg color]).any? && !value.empty?
        translation = vector(value.fetch('translation_mm', [0, 0, 0]), 'translation_mm')
        scale = vector(value.fetch('scale', [1, 1, 1]), 'scale', true)
        angle = value.fetch('rotation_z_deg', 0)
        fault('ARGUMENTS', 'Use a finite Z rotation from -3600 to 3600 degrees') unless angle.is_a?(Numeric) && angle.finite? && angle.abs <= 3600
        color = value['color']
        fault('ARGUMENTS', 'Use a #RRGGBB object color') if color && (!color.is_a?(String) || !color.match?(/\A#[0-9a-fA-F]{6}\z/))
        {'translation_mm' => translation, 'scale' => scale, 'rotation_z_deg' => angle.to_f, 'color' => color}
      end

      def transformation(value)
        centre = @scope['pivot']
        scaling = Geom::Transformation.scaling(centre, *value['scale'])
        rotation = Geom::Transformation.rotation(centre, [0, 0, 1], value['rotation_z_deg'] * Math::PI / 180.0)
        Geom::Transformation.translation(value['translation_mm'].map { |n| n / 25.4 }) * rotation * scaling
      end

      def edge_points(entities, transform, output, stack = [])
        entities.each do |entity|
          case entity
          when Sketchup::Edge
            output << entity.start.position.transform(transform) << entity.end.position.transform(transform)
            fault('PREVIEW_TOO_LARGE', 'Selected geometry exceeds 30,000 preview edges; use a smaller selection') if output.length > MAX_PREVIEW_POINTS
          when Sketchup::Group, Sketchup::ComponentInstance
            key = definition_id(entity.definition)
            fault('GEOMETRY_RECURSION', 'Recursive definitions are unsupported') if stack.include?(key)
            edge_points(entity.definition.entities, transform * entity.transformation, output, stack + [key])
          end
        end
      end

      def overlay_for(points, color)
        fault('HOST_VERSION_UNSUPPORTED', 'Native non-destructive preview requires SketchUp 2023 or newer') unless defined?(Sketchup::Overlay)
        @overlay_class ||= Class.new(Sketchup::Overlay) do
          def initialize(points, color)
            super('archjia.local_workbench.preview', 'ArchJIA local edit preview')
            @points, @color = points, color
          end
          def draw(view)
            view.drawing_color = @color
            view.line_width = 2
            view.draw(GL_LINES, @points) unless @points.empty?
          end
          def getExtents
            box = Geom::BoundingBox.new
            box.add(@points) unless @points.empty?
            box
          end
        end
        @overlay_class.new(points, color)
      end

      def preview(params)
        value = assert_scope(params)
        edit = changes(params['changes'])
        transform = transformation(edit)
        points = []
        @scope['objects'].each { |entity| edge_points(entity.definition.entities, transform * entity.transformation, points) }
        fault('PREVIEW_EMPTY', 'The selected geometry has no supported edge geometry') if points.empty?
        overlay = overlay_for(points, edit['color'] || '#D9B777')
        clear_preview
        fault('PREVIEW_UNAVAILABLE', 'SketchUp rejected the preview overlay') unless value.overlays.add(overlay)
        overlay.enabled = true
        @overlay, @preview_model = overlay, value
        @plan = {'plan_id' => SecureRandom.hex(16), 'scope_id' => @scope['scope_id'], 'changes' => edit,
                 'transform' => transform, 'state' => 'preview', 'preview_edge_count' => points.length / 2}
        @scope['pending_request']['delivery'] = 'preview_available' if @scope['pending_request']
        value.active_view.invalidate
        status.merge('model_modified' => false)
      end

      def protected_unchanged?(before, after, ids, added_material = nil)
        protected_before = before['roots'].reject { |key, _| ids.include?(key.to_i) }
        protected_after = after['roots'].reject { |key, _| ids.include?(key.to_i) }
        other_materials = after['materials'].reject { |key, _| key == added_material }
        protected_before == protected_after && before['definitions'] == after['definitions'] &&
          before['materials'] == other_materials && before['layers'] == after['layers'] &&
          before['model_attributes'] == after['model_attributes'] && before['units'] == after['units']
      end

      def apply(params)
        writable_project!
        fault('PLAN_REQUIRED', 'Preview the intended edit before applying') unless @plan && params['plan_id'] == @plan['plan_id']
        fault('PLAN_ALREADY_ATTEMPTED', 'This plan was already attempted; inspect the native result before recovery') unless @plan['state'] == 'preview'
        value = assert_scope({'scope_id' => @plan['scope_id']})
        @plan['state'] = 'attempted'
        began = false
        commit_invoked = false
        begin
          began = value.start_operation('ArchJIA local edit', true)
          fault('UNDO_OPERATION_REQUIRED', 'SketchUp did not start the native undo operation') unless began == true
          own_material = nil
          if @plan['changes']['color']
            own_material = value.materials.add('ArchJIA Local ' + @plan['plan_id'])
            own_material.color = @plan['changes']['color']
          end
          @scope['objects'].each do |entity|
            entity.transform!(@plan['transform'])
            entity.material = own_material if own_material
          end
          after = snapshot(value)
          @scope['ids'].each do |id|
            old = @scope['before']['roots'][id.to_s]
            current = after['roots'][id.to_s]
            fault('TARGET_CHANGED', 'A selected native object disappeared or changed identity') unless current && current[0...6] == old[0...6] && current[7..8] == old[7..8]
            expected_material = own_material ? material_key(own_material) : old[6]
            fault('TARGET_CHANGED', 'The selected object material did not match the reviewed change') unless current[6] == expected_material
            previous = Geom::Transformation.new(old[9])
            expected_matrix = (@plan['transform'] * previous).to_a
            fault('TARGET_CHANGED', 'The selected object transform did not match the reviewed change') unless current[9].zip(expected_matrix).all? { |a, b| (a - b).abs <= 1.0e-9 }
          end
          fault('PROTECTED_REGION_CHANGED', 'Protected geometry, definitions or attributes changed; the native operation will be aborted') unless protected_unchanged?(@scope['before'], after, @scope['ids'], own_material && material_key(own_material))
          commit_invoked = true
          @plan['commit_invoked'] = true
          committed = value.commit_operation
          @plan['commit_confirmed'] = committed == true
          began = false
          fault('COMMITTED_OUTCOME_REQUIRES_REVIEW', 'SketchUp did not confirm the commit outcome; inspect the native model before recovery') unless committed == true
          final_after = snapshot(value)
          fault('COMMITTED_OUTCOME_REQUIRES_REVIEW', 'The model changed during commit callbacks; the committed result needs review and was not automatically undone') unless final_after == after
          @plan['state'] = 'applied'
          @scope['pending_request']['delivery'] = 'applied' if @scope['pending_request']
          @plan['after_sha256'] = digest(final_after)
          @plan['committed'] = true
          clear_preview
          status.merge('ok' => true, 'model_modified' => true, 'committed' => true, 'protected_region_verified' => true,
            'undo' => 'Use SketchUp native Undo for the single ArchJIA local edit operation')
        rescue Exception => error
          if commit_invoked
            @plan['state'] = 'committed_requires_review'
            @plan['outcome_requires_review'] = true
          elsif began
            begin
              value.abort_operation
              restored = snapshot(value) == @scope['before']
              @plan['state'] = restored ? 'failed_aborted' : 'abort_requires_review'
              @plan['outcome_requires_review'] = !restored
            rescue Exception
              @plan['state'] = 'abort_requires_review'
              @plan['outcome_requires_review'] = true
            end
          else
            @plan['state'] = 'failed_not_started'
          end
          @scope['requires_refreeze'] = true
          clear_preview
          if @plan['outcome_requires_review']
            code = commit_invoked ? 'COMMITTED_OUTCOME_REQUIRES_REVIEW' : 'ABORT_OUTCOME_REQUIRES_REVIEW'
            fault(code, 'The native edit outcome needs review; no automatic replay or further undo was attempted. ' + error.message.to_s)
          end
          raise error
        end
      end

      def status
        value = model
        valid = @scope && value.equal?(@scope['model']) && identity(value) == @scope['binding']
        {'ok' => true, 'application' => 'sketchup', 'process_id' => Process.pid, 'version' => VERSION,
         'source_sha256' => SOURCE_SHA256, 'source_current' => Digest::SHA256.file(SOURCE_PATH).hexdigest == SOURCE_SHA256,
         'document_key' => SketchUpBridge.document_key(value), 'scope_valid_for_document' => !!valid,
         'scope' => valid ? {'scope_id' => @scope['scope_id'], 'ids' => @scope['ids'], 'count' => @scope['ids'].length,
           'bounds_mm' => @scope['bounds_mm'], 'dimensions_mm' => @scope['dimensions_mm'],
           'baseline_sha256' => @scope['baseline_sha256'], 'requires_refreeze' => !!@scope['requires_refreeze'], 'pending_request' => @scope['pending_request']} : nil,
         'plan' => valid && @plan ? @plan.reject { |key, _| key == 'transform' } : nil,
         'preview_visible' => !!(@overlay && valid && @overlay.enabled?), 'selection_count' => value.selection.length,
         'supported_scope' => 'Whole top-level groups/components; instance transforms and instance color only',
         'ai_route' => 'Current external AI client reads scope and pending_request through MCP; no provider credentials in this panel'}
      end

      def html_path
        standalone = File.join(__dir__, 'workbench.html')
        return standalone if File.file?(standalone)
        packaged = File.join(__dir__, 'workbench', 'index.html')
        return packaged if File.file?(packaged)
        direct = File.expand_path('../../assets/workbench/index.html', __dir__)
        return direct if File.file?(direct)
        config = SketchUpBridge.configuration_path
        if config
          paired = File.expand_path('../../assets/workbench/index.html', File.dirname(config))
          return paired if File.file?(paired)
        end
        fault('PANEL_ASSET_MISSING', 'The owned workbench HTML is missing; update the complete ArchJIA package')
      end

      def writable_project!
        fault('WORKBENCH_RELOAD_REQUIRED', 'The local-edit module changed on disk; safely reload the bridge before applying') unless Digest::SHA256.file(SOURCE_PATH).hexdigest == SOURCE_SHA256
        config = SketchUpBridge.configuration_path
        fault('PAIRED_BRIDGE_REQUIRED', 'Start the bridge paired to the intended ArchJIA project before applying') unless config && File.file?(config)
        root = File.expand_path('../..', File.dirname(config))
        expected = File.join(root, 'state', 'native', 'bridge.json')
        fault('PROJECT_IDENTITY_INVALID', 'The paired native configuration is not in the expected project') unless File.expand_path(config) == expected
        settings = JSON.parse(File.read(File.join(root, 'config', 'archjia.json'), encoding: 'UTF-8').sub(/\A\uFEFF/, ''))
        fault('PROJECT_IDENTITY_INVALID', 'The paired project does not identify ArchJIA') unless settings['product'] == 'ArchJIA'
        if File.exist?(File.join(root, 'managed-slot.json')) || File.exist?(File.join(root, 'managed-data.json')) || File.exist?(File.join(File.dirname(root), 'managed.json'))
          fault('MANAGED_WORKBENCH_NOT_SUPPORTED', 'Local workbench writes currently require a portable project, not a managed runtime slot')
        end
        # A native panel cannot use direct callbacks to clear/reinterpret the
        # original transport's migration barrier. This v1 conservatively keeps
        # every existing migration marker blocked, including historical verified
        # markers; use a clean portable extraction or a later attested adapter.
        if %w[relocation-gate.json relocation-recovery.json].any? { |name| File.exist?(File.join(root, 'state', 'native', name)) }
          fault('RELOCATION_WORKBENCH_NOT_SUPPORTED', 'This project has a relocation marker; local panel writes need a clean portable project or a separately implemented attestation route')
        end
        true
      rescue JSON::ParserError, Errno::ENOENT => error
        fault('PROJECT_IDENTITY_INVALID', 'Cannot inspect the paired project: ' + error.message.to_s)
      end

      def open_panel
        model
        unless @dialog && @dialog.visible?
          @dialog = UI::HtmlDialog.new(dialog_title: 'ArchJIA · Local Edit', preferences_key: 'archjia.local_workbench',
            width: 430, height: 760, min_width: 360, min_height: 540, resizable: true, style: UI::HtmlDialog::STYLE_DIALOG)
          @dialog.set_file(html_path)
          @dialog.add_action_callback('archjia_workbench_action') do |_context, payload|
            begin
              fault('ARGUMENTS', 'Panel payload is too large') unless payload.is_a?(String) && payload.bytesize <= 32_000
              request = JSON.parse(payload)
              result = handle('workbench_' + request.fetch('action'), request.fetch('params', {}))
            rescue Exception => error
              result = {'ok' => false, 'code' => error.respond_to?(:code) ? error.code : 'PANEL_ERROR', 'error' => error.message.to_s,
                        'outcome_requires_review' => !!(@plan && @plan['outcome_requires_review']),
                        'plan' => @plan ? @plan.reject { |key, _| key == 'transform' } : nil}
            end
            @dialog.execute_script('window.ArchJIAWorkbench.receive(' + JSON.generate(result) + ');') if @dialog
          end
          @dialog.set_on_closed do
            clear_preview
            @plan['state'] = 'cancelled' if @plan && @plan['state'] == 'preview'
            @scope['pending_request']['delivery'] = 'cancelled' if @scope && @scope['pending_request']
            @dialog = nil
          end
          @dialog.show
        else
          @dialog.bring_to_front
        end
        status.merge('panel_open' => true)
      end

      def canvas_url!(value)
        match = value.is_a?(String) && /\Ahttp:\/\/127\.0\.0\.1:([0-9]{4,5})\/#token=([0-9a-f]{64})\z/.match(value)
        fault('CANVAS_URL_INVALID', 'Use the authenticated local ArchJIA canvas service') unless match && match[1].to_i.between?(1024, 65535)
        value
      end

      def open_design_canvas(params)
        value = model
        url = canvas_url!(params['url'])
        unless @canvas_dialog && @canvas_dialog.visible?
          @canvas_dialog = UI::HtmlDialog.new(dialog_title: 'ArchJIA · 设计画布', preferences_key: 'archjia.design_canvas',
            width: 1180, height: 800, min_width: 760, min_height: 540, resizable: true, style: UI::HtmlDialog::STYLE_DIALOG)
          @canvas_dialog.set_on_closed { @canvas_dialog = nil; @canvas_url = nil }
          @canvas_dialog.set_url(url)
          @canvas_url = url
          @canvas_dialog.show
        else
          if @canvas_url != url
            @canvas_dialog.set_url(url)
            @canvas_url = url
          end
          @canvas_dialog.bring_to_front
        end
        identity(value).merge('ok' => true, 'application' => 'sketchup', 'canvas_panel_open' => true,
          'window_kind' => 'SketchUp HtmlDialog', 'source_sha256' => SOURCE_SHA256, 'model_geometry_changed' => false)
      end

      def handle(method, params = {})
        fault('ARGUMENTS', 'Workbench arguments must be an object') unless params.is_a?(Hash)
        case method
        when 'workbench_canvas_open' then open_design_canvas(params)
        when 'workbench_open' then open_panel
        when 'workbench_freeze' then freeze_scope
        when 'workbench_preview' then preview(params)
        when 'workbench_apply' then apply(params)
        when 'workbench_cancel'
          clear_preview
          @plan['state'] = 'cancelled' if @plan && @plan['state'] == 'preview'
          @scope['pending_request']['delivery'] = 'cancelled' if @scope && @scope['pending_request']
          status.merge('model_modified' => false)
        when 'workbench_status' then status
        when 'workbench_submit'
          assert_scope(params)
          prompt = params['prompt']
          fault('ARGUMENTS', 'Enter a request of 1..4000 characters') unless prompt.is_a?(String) && prompt.strip.length.between?(1, 4000) && !prompt.include?("\0")
          @scope['pending_request'] = {'request_id' => SecureRandom.hex(16), 'prompt' => prompt.strip,
            'scope_id' => @scope['scope_id'], 'delivery' => 'pending_external_client_read'}
          status.merge('request_queued' => true, 'request_sent_to_chat' => false)
        else fault('METHOD_UNSUPPORTED', 'Unsupported local workbench action')
        end
      end
    end
  end
end
