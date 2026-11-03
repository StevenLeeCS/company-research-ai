"""Execute the generated navigation script when Node is available for testing."""
import re
import shutil
import subprocess
import unittest

from company_research.process_render import render_process_html
from company_research.publication import publishable_research_process
from test_release_v1 import v1_fixture


@unittest.skipUnless(shutil.which('node'), 'Navigation execution check requires a local Node runtime.')
class ProcessNavigation(unittest.TestCase):
    def test_generated_script_opens_internal_targets_and_ignores_external_links(self):
        _, profile, process = v1_fixture()
        html = render_process_html(publishable_research_process(profile, process))
        script = re.search(r'<script>(.*?)</script>', html, re.S).group(1)
        harness = r'''
const assert = require('node:assert/strict');
const vm = require('node:vm');
let source = '';
process.stdin.setEncoding('utf8');
process.stdin.on('data', chunk => source += chunk);
process.stdin.on('end', () => {
  const compiled = new vm.Script(source);
  const events = {};
  const target = {tagName: 'DETAILS', open: false, scrolls: 0,
                  scrollIntoView() {this.scrolls++;}};
  const location = {hash: ''};
  const context = {location, decodeURIComponent,
    window: {addEventListener: (name, action) => events[name] = action},
    document: {getElementById: id => id === 'process-source-1' ? target : null,
               addEventListener: (name, action) => events[name] = action},
    setTimeout: action => action()};
  vm.createContext(context);
  compiled.runInContext(context);
  assert.equal(target.open, false);
  const click = href => events.click({target: {closest: () => ({
    getAttribute: name => name === 'href' ? href : null
  })}});
  location.hash = '#process-source-1';
  click('#process-source-1');
  assert.equal(target.open, true, 'Internal citation opens its source card');
  assert.equal(target.scrolls, 1);
  target.open = false;
  click('https://example.com/#process-source-1');
  assert.equal(target.open, false, 'External links do not open local cards');
  events.hashchange();
  assert.equal(target.open, true, 'Hash navigation opens its source card');
  target.open = false;
  compiled.runInContext(context);
  assert.equal(target.open, true, 'Initial deep link opens its source card');
});
'''
        result = subprocess.run(['node', '-e', harness], input=script, text=True,
                                encoding='utf-8', capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
