"""Execute the actual Ruby adapter with a read-only SDK double, in isolation.

The host SDK geometry checks are a separate live acceptance task. The optional
ARCHJIA_SKETCHUP_RUBY_DIR points at an installed SketchUp Ruby DLL; it is loaded
only into a fresh Python subprocess, never into SketchUp or the test runner.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
BRIDGE = ROOT / "bridges/sketchup/bridge.rb"
SELF_TEST = ROOT / "bridges/sketchup/self_test.rb"

EMBED = r'''
import ctypes, os, pathlib, sys
directory = pathlib.Path(sys.argv[1])
handle = os.add_dll_directory(str(directory))
dll = next(directory.glob("*ruby*.dll"))
ruby = ctypes.CDLL(str(dll))
argc = ctypes.c_int(1)
argv_data = (ctypes.c_char_p * 2)(b"archjia-isolated-ruby-test", None)
argv = ctypes.cast(argv_data, ctypes.POINTER(ctypes.c_char_p))
ruby.ruby_sysinit.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.POINTER(ctypes.c_char_p))]
ruby.ruby_sysinit(ctypes.byref(argc), ctypes.byref(argv))
ruby.ruby_setup.restype = ctypes.c_int
if ruby.ruby_setup() != 0:
    raise RuntimeError("Embedded Ruby setup failed")
options = (ctypes.c_char_p * 5)(b"archjia-isolated-ruby-test", b"-EUTF-8", b"-e", b"", None)
ruby.ruby_options.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_char_p)]
ruby.ruby_options.restype = ctypes.c_void_p
ruby.ruby_options(4, options)
ruby.rb_eval_string_protect.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_int)]
ruby.rb_eval_string_protect.restype = ctypes.c_size_t
ruby.rb_errinfo.restype = ctypes.c_size_t
ruby.rb_obj_as_string.argtypes = [ctypes.c_size_t]
ruby.rb_obj_as_string.restype = ctypes.c_size_t
ruby.rb_string_value_cstr.argtypes = [ctypes.POINTER(ctypes.c_size_t)]
ruby.rb_string_value_cstr.restype = ctypes.c_char_p
stdlib = directory / "Tools/RubyStdLib"
paths = [str(stdlib), str(stdlib / "platform_specific")]
code = "$LOAD_PATH.unshift(" + ",".join(repr(p.replace('\\','/')) for p in paths) + ");\n"
code += "Encoding.const_set(:UTF_8, Encoding.find('UTF-8')) unless Encoding.const_defined?(:UTF_8);\n"
code += pathlib.Path(sys.argv[2]).read_text(encoding="utf-8")
state = ctypes.c_int(0)
ruby.rb_eval_string_protect(code.encode("utf-8"), ctypes.byref(state))
if state.value:
    value = ctypes.c_size_t(ruby.rb_obj_as_string(ruby.rb_errinfo()))
    print(ruby.rb_string_value_cstr(ctypes.byref(value)).decode("utf-8", errors="replace"), file=sys.stderr)
    sys.exit(1)
'''


def run_ruby(source: str, directory: Path):
    script = directory / "runner.rb"
    # Shared read-only SDK-double observer surface. Real SketchUp supplies
    # these classes/methods; isolated tests never load or modify a live host.
    observers = '''
module Sketchup
  class AppObserver; end
  class ModelObserver; end
  module IsolatedModelObservers
    def add_observer(observer); (@isolated_observers ||= []) << observer; true; end
    def remove_observer(observer); (@isolated_observers ||= []).delete(observer); true; end
  end
  def self.add_observer(observer); (@isolated_app_observers ||= []) << observer; true; end
  def self.remove_observer(observer); (@isolated_app_observers ||= []).delete(observer); true; end
  singleton_class.prepend(Module.new do
    def active_model(*args)
      model = super
      model.extend(IsolatedModelObservers) unless model.respond_to?(:add_observer)
      model
    end
  end)
end
'''
    script.write_text(observers + source, encoding="utf-8")
    executable = shutil.which("ruby")
    ruby_dir = os.environ.get("ARCHJIA_SKETCHUP_RUBY_DIR")
    if executable:
        command = [executable, str(script)]
    elif ruby_dir and list(Path(ruby_dir).glob("*ruby*.dll")):
        command = [sys.executable, "-I", "-c", EMBED, ruby_dir, str(script)]
    else:
        raise unittest.SkipTest("Ruby CLI unavailable; set ARCHJIA_SKETCHUP_RUBY_DIR for an installed SketchUp Ruby DLL")
    completed = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=45)
    if completed.returncode:
        raise AssertionError(f"Ruby subprocess failed ({completed.returncode}): {completed.stderr[-4000:]} {completed.stdout[-1000:]}")


class NativeSketchUpTests(unittest.TestCase):
    def test_listener_lifecycle_main_thread_dispatch_and_expired_work(self):
        with tempfile.TemporaryDirectory(prefix="archjia-ruby-lifecycle-") as temporary:
            directory = Path(temporary)
            output = directory / "result.json"
            source = f'''
require 'json'
load {json.dumps(str(BRIDGE).replace(chr(92), '/'))}
module UI
  def self.start_timer(seconds, repeat, &block); @callback = block; 1; end
  def self.stop_timer(id); @stopped = id; end
end
module Sketchup
  class ReadOnlyModel
    def guid; 'lifecycle-test'; end
    def path; ''; end
    def title; 'Isolated adapter test'; end
    def modified?; false; end
    def active_path; nil; end
    def entities; []; end
  end
  def self.active_model; @model ||= ReadOnlyModel.new; end
end
b = ArchJIA::SketchUpBridge
probe = TCPServer.new('127.0.0.1', 0)
port = probe.addr[1]; probe.close
directory = {json.dumps(str(directory).replace(chr(92), '/'))}
token_path = File.join(directory, 'token')
File.write(token_path, 'ab' * 32)
config_path = File.join(directory, 'bridge.json')
File.write(config_path, JSON.generate({{'protocol'=>b::PROTOCOL,'token_file'=>token_path,'script_roots'=>[directory],'endpoints'=>{{'sketchup'=>{{'host'=>'127.0.0.1','port'=>port}}}}}}))
started = b.start(config_path)
raise 'wrong port' unless started['port'] == port && started['process_id'] == Process.pid
checks = ['listener_started_explicitly']
begin
  b.start(config_path)
  raise 'reentrant start accepted'
rescue ArchJIA::SketchUpBridge::Fault => error
  raise error unless error.code == 'ALREADY_RUNNING'
end
request = {{'protocol'=>b::PROTOCOL,'request_id'=>'lifecycle_read_000001','token'=>'ab'*32,'method'=>'get_document_info','params'=>{{}}}}
response_queue = Queue.new
client_thread = Thread.new do
  socket = TCPSocket.new('127.0.0.1', port)
  socket.write(JSON.generate(request) + "\\n")
  response_queue << JSON.parse(socket.gets)
  socket.close
end
deadline = b.monotonic + 5
while response_queue.empty? && b.monotonic < deadline
  b.pump
  sleep(0.01)
end
raise 'UI dispatch did not complete' if response_queue.empty?
response = response_queue.pop
client_thread.join
raise 'read failed' unless response['ok'] && response['result']['title'] == 'Isolated adapter test'
checks << 'reentrant_start_preserves_listener'
checks << 'real_socket_ui_dispatch'
reply = SizedQueue.new(1)
b.instance_variable_get(:@inbound).push([request.merge('request_id'=>'expired_write_0000001','method'=>'create_box'),b.monotonic - 1,reply])
b.pump
expired = reply.pop
raise 'expired request ran SDK' unless expired['ok'] == false && expired['error']['code'] == 'EXPIRED'
checks << 'expired_write_not_dispatched'
b.stop
raise 'UI timer remained active' unless UI.instance_variable_get(:@stopped) == 1
begin
  socket = TCPSocket.new('127.0.0.1', port)
  socket.close
  raise 'listener remained active'
rescue Errno::ECONNREFUSED
  checks << 'listener_stopped'
end
File.write({json.dumps(str(output).replace(chr(92), '/'))}, JSON.generate({{'ok'=>true,'checks'=>checks}}))
'''
            run_ruby(source, directory)
            result = json.loads(output.read_text(encoding="utf-8"))
            self.assertTrue(result["ok"])
            self.assertEqual(len(result["checks"]), 5)

    def test_adapter_runtime_protocol_guards_and_script_failures(self):
        with tempfile.TemporaryDirectory(prefix="archjia-ruby-check-") as temporary:
            directory = Path(temporary)
            output = directory / "result.json"
            source = f'''
require 'json'
RubyVM::InstructionSequence.compile_file({json.dumps(str(BRIDGE).replace(chr(92), '/'))})
module Sketchup
  class ReadOnlyModel
    def guid; 'self-test-model'; end
    def path; ''; end
    def title; 'Self test'; end
    def modified?; false; end
    def active_path; nil; end
    def entities; []; end
  end
  def self.active_model; @model ||= ReadOnlyModel.new; end
end
load {json.dumps(str(SELF_TEST).replace(chr(92), '/'))}
result = ArchJIA::SketchUpBridge::SelfTest.run
File.write({json.dumps(str(output).replace(chr(92), '/'))}, JSON.generate(result))
'''
            run_ruby(source, directory)
            result = json.loads(output.read_text(encoding="utf-8"))
            self.assertTrue(result["ok"])
            self.assertEqual(result["protocol"], "archjia.bridge/1")
            self.assertFalse(result["native_model_modified"])
            self.assertGreaterEqual(result["tests_passed"], 24)
            self.assertIn("syntax_failure_visible", result["checks"])
            self.assertIn("duplicate_id_rejected", result["checks"])
            self.assertIn("off_thread_sdk_rejected", result["checks"])

    def test_real_socket_auth_limits_ui_queue_and_timeout(self):
        with tempfile.TemporaryDirectory(prefix="archjia-ruby-socket-") as temporary:
            directory = Path(temporary)
            output = directory / "result.json"
            source = f'''
require 'json'
load {json.dumps(str(BRIDGE).replace(chr(92), '/'))}
b = ArchJIA::SketchUpBridge
b.instance_variable_set(:@token, 'ab' * 32)
request = {{'protocol'=>b::PROTOCOL,'request_id'=>'socket_test_00000001','token'=>'ab'*32,'method'=>'get_document_info','params'=>{{}}}}
checks = []
server = TCPServer.new('127.0.0.1', 0)
port = server.addr[1]
client = TCPSocket.new('127.0.0.1', port)
peer = server.accept
client.write(JSON.generate(request) + "\\n")
parsed = b.read_frame(peer)
raise 'frame changed' unless parsed == request && b.authenticate(parsed)
checks << 'real_socket_ndjson_authenticated'
client.close; peer.close
client = TCPSocket.new('127.0.0.1', port)
peer = server.accept
client.write('{{bad-json}}' + "\\n")
begin
  b.read_frame(peer)
  raise 'bad JSON accepted'
rescue ArchJIA::SketchUpBridge::Fault => error
  raise error unless error.code == 'JSON'
  checks << 'malformed_json_rejected'
end
client.close; peer.close
client = TCPSocket.new('127.0.0.1', port)
peer = server.accept
client.write(JSON.generate(request.merge('token'=>'00'*32)) + "\\n")
worker = Thread.new {{ b.serve_socket(peer) }}
response = JSON.parse(client.gets)
worker.join
raise 'unauthorized accepted' unless response['ok'] == false && response['error']['code'] == 'UNAUTHORIZED'
checks << 'unauthorized_socket_rejected_before_sdk'
client.close
client = TCPSocket.new('127.0.0.1', port)
peer = server.accept
client.write(JSON.generate(request.merge('params'=>{{'timeout_seconds'=>1}})) + "\\n")
b.instance_variable_set(:@inbound, SizedQueue.new(1))
worker = Thread.new {{ b.serve_socket(peer) }}
response = JSON.parse(client.gets)
worker.join
raise 'timeout falsely succeeded' unless response['ok'] == false && response['error']['code'] == 'RESPONSE_TIMEOUT'
queued = b.instance_variable_get(:@inbound).pop
raise 'UI work not queued' unless queued[0]['request_id'] == request['request_id'] && queued[1] < b.monotonic
checks << 'unserved_ui_request_times_out_without_execution'
client.close; server.close
File.write({json.dumps(str(output).replace(chr(92), '/'))}, JSON.generate({{'ok'=>true,'checks'=>checks}}))
'''
            run_ruby(source, directory)
            result = json.loads(output.read_text(encoding="utf-8"))
            self.assertTrue(result["ok"])
            self.assertEqual(len(result["checks"]), 4)


if __name__ == "__main__":
    unittest.main()
