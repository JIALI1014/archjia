# ArchJIA private local pairing for the self-contained SketchUp bridge.
require 'json'
require 'digest'
require 'fileutils'
require 'securerandom'
module ArchJIA
  module SketchUpPairing
    SCHEMA = 'archjia-sketchup-pairing/1'.freeze
    class << self
      def path_key(path)
        value = File.expand_path(path).tr('\\', '/')
        RUBY_PLATFORM.match?(/mswin|mingw/i) ? value.downcase : value
      end
      def pairing_path
        override = ENV['ARCHJIA_SKETCHUP_PAIRING_FILE']
        return File.expand_path(override) if override && !override.empty?
        base = if RUBY_PLATFORM.include?('darwin')
                 File.join(Dir.home, 'Library', 'Application Support')
               elsif RUBY_PLATFORM.match?(/mswin|mingw/i)
                 ENV['LOCALAPPDATA'] || ENV['APPDATA'] || File.join(Dir.home, 'AppData', 'Local')
               else
                 ENV['XDG_DATA_HOME'] || File.join(Dir.home, '.local', 'share')
               end
        File.join(base, 'ArchJIA', 'sketchup-pairing.json')
      end
      def read_json(path)
        raise 'Pairing/config file exceeds 64 KiB' if File.size(path) > 65_536
        data = JSON.parse(File.read(path, encoding: 'UTF-8').sub(/\A\uFEFF/, ''))
        raise 'Expected a JSON object' unless data.is_a?(Hash)
        data
      end
      def resolve_config(pointer)
        raise 'Unsupported pairing schema' unless pointer['schema_version'] == SCHEMA && pointer['protocol'] == SketchUpBridge::PROTOCOL
        path = pointer['config_file']
        raise 'Configuration must be an absolute local path' unless SketchUpBridge.absolute_path?(path)
        root = pointer['project_root']
        raise 'Pairing must declare an available project root' unless SketchUpBridge.absolute_path?(root) && File.directory?(root)
        raise 'Pairing config must belong to its declared project' unless path_key(path) == path_key(File.join(root, 'state', 'native', 'bridge.json'))
        raise 'Pairing project identity is not ArchJIA' unless read_json(File.join(root, 'config', 'archjia.json'))['product'] == 'ArchJIA'
        raise 'Pairing points at an unavailable project/config; pair again after moving it' unless File.file?(path)
        config = read_json(path)
        raise 'Incompatible native configuration' unless config['protocol'] == SketchUpBridge::PROTOCOL
        endpoint = config.fetch('endpoints').fetch('sketchup')
        raise 'Only loopback endpoints are supported' unless endpoint['host'] == '127.0.0.1' && endpoint['port'].is_a?(Integer) && endpoint['port'].between?(1024, 65_535)
        token = config['token_file']
        raise 'Credential file must be absolute and present' unless SketchUpBridge.absolute_path?(token) && File.file?(token)
        raise 'Moved configuration still references a previous project; use the explicit directory migration command' unless path_key(token) == path_key(File.join(root, 'state', 'native', 'bridge-token'))
        raise 'Invalid private credential' unless File.read(token, encoding: 'UTF-8').strip.match?(/\A[0-9a-fA-F]{64}\z/)
        roots = config['script_roots']
        raise 'Owned script roots must be available' unless roots.is_a?(Array) && !roots.empty? && roots.all? { |root| SketchUpBridge.absolute_path?(root) && File.directory?(root) }
        File.expand_path(path)
      end
      def start_if_paired
        path = pairing_path
        return {'state' => 'UNPAIRED', 'pairing_file' => path} unless File.file?(path)
        config = resolve_config(read_json(path))
        if SketchUpBridge.running?
          actual = SketchUpBridge.configuration_path
          same = actual && path_key(actual) == path_key(config)
          return {'state' => same ? 'ALREADY_RUNNING' : 'RESTART_REQUIRED', 'pairing_file' => path}
        end
        SketchUpBridge.start(config)
        {'state' => 'STARTED', 'pairing_file' => path, 'config_file' => config}
      end
      def pair_project(directory)
        root = File.expand_path(directory)
        settings = read_json(File.join(root, 'config', 'archjia.json'))
        raise 'Choose an ArchJIA project directory' unless settings['product'] == 'ArchJIA'
        config = File.join(root, 'state', 'native', 'bridge.json')
        pointer = {'schema_version' => SCHEMA, 'protocol' => SketchUpBridge::PROTOCOL, 'config_file' => config, 'project_root' => root}
        resolve_config(pointer)
        path = pairing_path
        if File.file?(path)
          previous = read_json(path)
          raise 'Pairing path is occupied by another format; preserved' unless previous['schema_version'] == SCHEMA
          FileUtils.cp(path, path + '.backup-' + SecureRandom.hex(8))
        end
        FileUtils.mkdir_p(File.dirname(path))
        temporary = path + '.' + SecureRandom.hex(8) + '.tmp'
        File.open(temporary, File::WRONLY | File::CREAT | File::EXCL, encoding: 'UTF-8') { |file| file.write(JSON.generate(pointer)) }
        File.rename(temporary, path)
        start_if_paired
      end
    end
  end
end
