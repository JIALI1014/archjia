# ArchJIA explicit session entry for SketchUp's -RubyStartup switch.
# Keep an existing bridge/session intact; no profile or document is modified.
require_relative 'bridge' unless defined?(ArchJIA::SketchUpBridge)
require_relative 'pairing' unless defined?(ArchJIA::SketchUpPairing)

module ArchJIA
  module SketchUpSessionBootstrap
    class << self
      attr_reader :last_state

      def schedule
        return @timer if @scheduled
        @scheduled = true
        @timer = UI.start_timer(0.0, false) do
          begin
            @last_state = SketchUpPairing.start_if_paired
            unless %w[STARTED ALREADY_RUNNING].include?(@last_state['state'])
              warn('ArchJIA session: ' + @last_state['state'])
            end
          rescue StandardError => error
            @last_state = {'state' => 'FAILED', 'error_class' => error.class.to_s,
                           'message' => error.message.to_s[0, 2000]}
            warn('ArchJIA session: ' + error.class.to_s + ': ' + error.message.to_s)
          ensure
            @scheduled = false
          end
        end
      end
    end
  end
end

ArchJIA::SketchUpSessionBootstrap.schedule
