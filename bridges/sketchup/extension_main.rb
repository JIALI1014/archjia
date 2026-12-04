# ArchJIA self-contained bridge entry point. No fixed project directory.
require_relative 'bridge'
require_relative 'pairing'
module ArchJIA
  module PortableSketchUpEntry
    unless defined?(INITIALIZED)
      INITIALIZED = true
      UI.start_timer(0.0, false) do
        begin
          state = SketchUpPairing.start_if_paired
          warn('ArchJIA bridge: ' + state['state']) unless %w[STARTED ALREADY_RUNNING].include?(state['state'])
        rescue Exception => error
          warn('ArchJIA bridge pairing: ' + error.class.to_s + ': ' + error.message.to_s)
        end
      end
      menu = UI.menu('Plugins').add_submenu('ArchJIA Bridge')
      menu.add_item('Local Edit Workbench...') do
        begin
          require_relative 'workbench'
          ArchJIA::LocalWorkbench.open_panel
        rescue Exception => error
          UI.messagebox('ArchJIA local workbench: ' + error.message.to_s)
        end
      end
      menu.add_item('Pair with local project...') do
        directory = UI.select_directory(title: 'Select ArchJIA project directory')
        if directory
          begin
            UI.messagebox('ArchJIA: ' + SketchUpPairing.pair_project(directory)['state'])
          rescue Exception => error
            UI.messagebox('ArchJIA pairing failed: ' + error.message.to_s)
          end
        end
      end
      menu.add_item('Start paired bridge') do
        begin
          UI.messagebox('ArchJIA: ' + SketchUpPairing.start_if_paired['state'])
        rescue Exception => error
          UI.messagebox('ArchJIA bridge: ' + error.message.to_s)
        end
      end
    end
  end
end
