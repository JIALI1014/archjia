# ArchJIA owned SketchUp entry point.
require 'sketchup.rb'
require 'extensions.rb'
module ArchJIA
  unless defined?(PORTABLE_EXTENSION_REGISTERED)
    extension = SketchupExtension.new('ArchJIA Native Bridge', 'archjia_bridge/main')
    extension.description = 'Self-contained local bridge; private project pairing is configured separately.'
    extension.version = '0.5.0'
    extension.creator = 'ArchJIA'
    Sketchup.register_extension(extension, true)
    PORTABLE_EXTENSION_REGISTERED = true
  end
end
