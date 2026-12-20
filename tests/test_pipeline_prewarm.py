"""The pipeline prewarm's loader leaves out keys whose counts do not decode sanely (issue #248):
build_pipeline loops over nattr / nbind / ncol into fixed stack arrays, and a record file or a
starter list carried in a port can hold a damaged key that would overflow a prewarm thread's stack."""
from pathlib import Path
import re, unittest

ROOT = Path(__file__).resolve().parents[1]
DM = ROOT / 'nxnative/dm'
INC = DM / 'android/gfx_vk_exec_pipelines.inc'


class PipelinePrewarmSanity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = INC.read_text(encoding='utf-8')

    def test_the_check_bounds_match_pkeys_arrays(self):
        # the counts the check refuses must be the counts build_pipeline's loops would index: parse
        # both from the source, so growing an array flags the check (and vice versa) at the next test run
        arrays = dict(re.findall(r'\b(attr|bind|cfmt)\[(\d+)\]', self.src[:self.src.index('} pkey;')]))
        self.assertEqual(sorted(arrays), ['attr', 'bind', 'cfmt'], f'pkey lost one of its counted arrays: {arrays}')
        lines = [l for l in self.src.splitlines() if 'k.nattr > ' in l and 'k.nbind > ' in l]
        self.assertEqual(len(lines), 1, f'expected the sanity check once in pipe_load, got: {lines}')
        line = lines[0]
        bounds = {counted: int(n) for counted, n in re.findall(r'k\.(nattr|nbind|ncol) > (\d+)', line)}
        self.assertEqual(bounds, {'nattr': int(arrays['attr']), 'nbind': int(arrays['bind']), 'ncol': int(arrays['cfmt'])},
                         f'the check bounds {bounds} disagree with the arrays {arrays}')
        self.assertIn('!k.key[0]', line, 'the check refuses a key with no vertex shader (build_pipeline needs stg[0])')
        self.assertIn('k.samples > 16', line, 'the check caps the sample count at the arrays it can name')
        self.assertIn('(k.samples & (k.samples - 1))', line, 'the check lets sample counts of 0, 1, 2, 4, 8 and 16 through only')

    def test_prewarm_counts_and_reports_the_left_out_keys(self):
        start = self.src[self.src.index('static void prewarm_start'):]
        self.assertRegex(start, r'size_t cap = 0, bad = 0, sbad = 0;')
        self.assertIn('pipe_load(path, &g_pw, &g_pw_n, &cap, &magic, &bad)', start)
        self.assertIn('pipe_load(seed, &g_pw, &g_pw_n, &cap, NULL, &sbad)', start)
        self.assertRegex(start, r'if \(bad \|\| sbad\) LOG\("\[RED\] \[vk\] prewarm: left out')

    def test_the_wait_switch_is_a_profile_setting(self):
        # porter never writes DM_VK_PREWARM_WAIT, and the app's profile is what may set it
        row = next(l for l in (DM / 'settings.tsv').read_text(encoding='utf-8').splitlines() if l.startswith('DM_VK_PREWARM_WAIT\t'))
        self.assertEqual(row.split('\t')[3], 'profile', f'settings.tsv: {row}')


if __name__ == '__main__':
    unittest.main()
