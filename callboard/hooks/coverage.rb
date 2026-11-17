# Ruby's own coverage of a run of the project's tests (callboard/unittests.py puts it in RUBYOPT when the Coverage block
# measures them): its Coverage module started before the tests load anything, and each Ruby process's lines written, as
# JSON ({file: [each line's count, null where it isn't code]}), into the folder CALLBOARD_RUBY_COVERAGE names when the
# process ends. Nothing to install: it comes with Ruby (2.6 on). A project that runs SimpleCov has it started already:
# its own run is left as it is.
require "coverage"

unless Coverage.respond_to?(:running?) && Coverage.running?
  Coverage.start(lines: true)
  # (at_exit runs last-registered first: this one, required before the test framework's own, runs after the tests)
  at_exit do
    folder = ENV["CALLBOARD_RUBY_COVERAGE"]
    if folder && File.directory?(folder) && Coverage.running?
      require "json"
      got = Coverage.result.transform_values { |v| v.is_a?(Hash) ? v[:lines] : v }
      File.write(File.join(folder, "#{Process.pid}.json"), JSON.generate(got))
    end
  end
end
