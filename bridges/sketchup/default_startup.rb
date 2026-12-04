# ArchJIA owned default-profile startup recovery.
# Uses the normal extension registration path; never directly enables a
# disabled extension or changes SketchUp loading/security preferences.
require 'sketchup.rb'
require 'extensions.rb'
require 'json'
require 'fileutils'
module ArchJIA
  module DefaultProfileStartup
    def self.record(value)
      base = ENV['LOCALAPPDATA'] || ENV['APPDATA']
      return unless base
      folder = File.join(base, 'ArchJIA', 'diagnostics')
      FileUtils.mkdir_p(folder)
      File.write(File.join(folder, "sketchup-default-#{Process.pid}.json"),
                 JSON.generate(value.merge('process_id' => Process.pid)))
    rescue StandardError
      # A diagnostic failure must not change extension or document behavior.
    end
    unless defined?(SCHEDULED)
      SCHEDULED = true
      UI.start_timer(0.0, false) do
        begin
          if defined?(ArchJIA::PORTABLE_EXTENSION_REGISTERED)
            record('state' => 'STANDARD_LOADER_ALREADY_REGISTERED')
          else
            # Some migrated Windows profiles are scanned through both a user
            # alias and a mis-encoded canonical path. Native loader dedup can
            # skip the file before Ruby registration. Resolve through the host
            # and run ONLY our standard loader, whose register_extension call
            # still honors SketchUp's persisted extension enable preference.
            path = Sketchup.find_support_file('archjia_bridge.rb', 'Plugins')
            raise 'Owned standard loader is unavailable' unless path && File.file?(path)
            load path
            registered = !!defined?(ArchJIA::PORTABLE_EXTENSION_REGISTERED)
            record('state' => registered ? 'STANDARD_LOADER_RECOVERED' : 'REGISTRATION_NOT_PROVEN',
                   'loader' => path, 'direct_main_load' => false)
          end
        rescue Exception => error
          record('state' => 'DEFAULT_START_FAILED', 'error_type' => error.class.to_s,
                 'error' => error.message.to_s[0, 1200])
          warn('ArchJIA default startup: ' + error.message.to_s)
        end
      end
    end
  end
end
