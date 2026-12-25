"""sg-lang-deslop 검사기 회귀 테스트 — python3 -m unittest discover -s <이 폴더> -p 'test_*.py'"""
import collections
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SCAN = os.path.join(HERE, '..', 'scripts', 'scan.py')
CASES = os.path.join(HERE, 'fixtures', 'cases.json')
RANK = {'🔴': 1, '🟡': 2, '⚪': 3}


sys.path.insert(0, os.path.dirname(SCAN))
import scan as scanner  # noqa: E402


def run(*args):
    """검사기를 이 프로세스에서 돌린다. 사례마다 새로 띄우면 형태소 분석기를 매번 읽어 몇 분이 걸린다.
    명령줄 그대로의 동작은 -S로 띄우는 시험들과 CommandLine 이 본다."""
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.object(sys, 'argv', ['scan.py', *map(str, args)]), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = scanner.main()
        except SystemExit as e:
            code = e.code
    return types.SimpleNamespace(returncode=code, stdout=out.getvalue(), stderr=err.getvalue())


def write(tmp, name, text):
    path = os.path.join(tmp, name)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)
    return path


class Cases(unittest.TestCase):
    def test_cases(self):
        with open(CASES, encoding='utf-8') as f:
            cases = json.load(f)
        for c in cases:
            with self.subTest(c['name']), tempfile.TemporaryDirectory() as tmp:
                path = write(tmp, 'case' + c.get('ext', '.md'), c['text'])
                r = run(path, '--genre', c['genre'], '--level', '적극', '--json')
                self.assertIn(r.returncode, (0, 1), r.stderr)
                hits = json.loads(r.stdout)['files'][0]['hits']
                worst, count = {}, collections.Counter()
                for h in hits:
                    count[h['rule']] += 1
                    if h['rule'] not in worst or RANK[h['sev']] < RANK[worst[h['rule']]]:
                        worst[h['rule']] = h['sev']
                for rule, sev in c.get('expect', {}).items():
                    self.assertEqual(worst.get(rule), sev, f'{rule}: {hits}')
                for rule, n in c.get('count', {}).items():
                    self.assertEqual(count[rule], n, f'{rule}: {hits}')
                for rule in c.get('absent', []):
                    self.assertNotIn(rule, worst, f'{rule}: {hits}')


class Resume(unittest.TestCase):
    def test_resume_guess_and_fact_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            before = write(tmp, '경력기술서.md', 'API 5개 구축')
            after = write(tmp, '이력서.md', 'API 구축')
            result = json.loads(run(before, '--json').stdout)['files'][0]
            self.assertEqual(result['genre'], '이력서')
            self.assertIn('P21', [hit['rule'] for hit in result['hits']])
            self.assertEqual(run('gate', before, after).returncode, 1)


class ScreenLabelFallback(unittest.TestCase):
    def test_screen_title_stays_yellow(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write(tmp, 'screen.md', '# B면 더하기\n')
            r = subprocess.run([sys.executable, '-S', SCAN, path, '--genre', '화면', '--json'], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            hits = json.loads(r.stdout)['files'][0]['hits']
            self.assertEqual([h['sev'] for h in hits if h['rule'] == 'P17'], ['🟡'])

    def test_screen_labels_without_kiwi(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write(tmp, 'screen.json', json.dumps({'a': '보이는 칩', 'b': '숨긴 칩', 'c': '10MB 넘는 사진', 'd': '칠할 건물', 'e': '칠하는 중'}, ensure_ascii=False))
            r = subprocess.run([sys.executable, '-S', SCAN, path, '--genre', '화면', '--json'], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            matches = [h['match'] for h in json.loads(r.stdout)['files'][0]['hits'] if h['rule'] == 'P16']
            self.assertEqual(matches, ['보이는 칩', '숨긴 칩', '10MB 넘는 사진'])


class ScreenGuide(unittest.TestCase):
    """화면 안내(P18)·조사(P19)와 게이트. 필요한 안내를 사용자에게 직접 말하게 고친 것은 통과해야 한다."""
    BEFORE = '세로 줄마다 같은 모양의 창으로 맞춥니다.\n'

    def gate(self, before, after):
        with tempfile.TemporaryDirectory() as tmp:
            return run('gate', write(tmp, 'b.md', before), write(tmp, 'a.md', after), '--genre', '화면')

    def test_direct_instruction_passes_gate(self):
        r = self.gate('필요 없는 창을 눌러서 지우거나 붓으로 지웁니다.\n', '지울 창문을 눌러 주세요. 넓은 곳은 붓으로 칠해 주세요.\n')
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_new_particle_slip_fails_gate(self):
        r = self.gate(self.BEFORE, '같은 세로줄에 있는 창문은 모양을 맞춰요.\n')
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn('P19', r.stdout)
        self.assertEqual(self.gate(self.BEFORE, '같은 세로줄에 있는 창문의 모양을 맞춰요.\n').returncode, 0)

    def test_folder_walk_reads_message_keys_not_documents(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, 'README.md', '사진을 올리면 건물을 찾아요.\n결과는 목록에 저장돼요.\n왼쪽 단추로 사진을 올리고 건물을 분리합니다.\n')
            write(tmp, 'ko.json', json.dumps({'guide': '필요 없는 창을 붓으로 지웁니다.', 'loadFailed': '그림을 불러오지 못함',
                                              'stored': '측벽 목록에 저장됨'}, ensure_ascii=False))
            r = run(tmp, '--genre', '화면', '--rule', 'P18', '--json')
            self.assertEqual(r.returncode, 1, r.stderr)
            hits = [(os.path.basename(f['path']), h['rule']) for f in json.loads(r.stdout)['files'] for h in f['hits']]
            self.assertEqual(hits, [('ko.json', 'P18')])
            r = run(os.path.join(tmp, 'README.md'), '--genre', '화면', '--rule', 'P18', '--json')
            self.assertEqual(r.returncode, 1, r.stderr)

    def test_particle_check_without_kiwi(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write(tmp, 'screen.json', json.dumps({
                'a': '같은 세로줄에 있는 창문은 모양을 맞춰요.', 'b': '아래 표에도 같은 값을 적습니다.',
                'c': '레이어는 이름을 바꿔요.'}, ensure_ascii=False))
            r = subprocess.run([sys.executable, '-S', SCAN, path, '--genre', '화면', '--json'], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            matches = [h['match'] for h in json.loads(r.stdout)['files'][0]['hits'] if h['rule'] == 'P19']
            self.assertEqual(matches, ['창문은 모양을 맞춰요.'])


class StyleChecks(unittest.TestCase):
    def scan(self, text, *options):
        with tempfile.TemporaryDirectory() as tmp:
            path = write(tmp, 'script.md', text)
            r = subprocess.run([sys.executable, '-S', SCAN, path, '--genre', '영상', '--json', *options],
                               capture_output=True, text=True)
            self.assertIn(r.returncode, (0, 1), r.stderr)
            return json.loads(r.stdout)['files'][0]['hits']

    def test_object_agreement_is_optional(self):
        text = '빗물 얘기에 의원이 장관한테 수돗물을 따져 버리는데요.\n'
        self.assertNotIn('S1', [h['rule'] for h in self.scan(text)])
        self.assertIn('S1', [h['rule'] for h in self.scan(text, '--style')])
        self.assertNotIn('S1', [h['rule'] for h in self.scan('수돗물이 나오냐고 따져 묻는데요. 이유를 따졌습니다.', '--style')])

    def test_repeated_endings_threshold_and_minimum(self):
        repeated = '그렇게 말해 버리는데요.\n'
        normal = '다른 얘기입니다.\n'
        def rules(text): return [h['rule'] for h in self.scan(text, '--style')]
        self.assertIn('S2', rules(repeated * 3 + normal * 2))
        self.assertNotIn('S2', rules(repeated * 2 + normal * 3))
        self.assertNotIn('S2', rules(repeated * 2))
        self.assertNotIn('S2', rules('「그렇게 말해 버리는데요.」\n' * 5))


class ReadAloudIntegration(unittest.TestCase):
    def test_optional_analysis_and_structured_script(self):
        with tempfile.TemporaryDirectory() as tmp:
            module = os.path.join(tmp, 'kiwipiepy.py')
            with open(module, 'w', encoding='utf-8') as f:
                f.write("class Token:\n def __init__(self, form, tag): self.form, self.tag = form, tag\n"
                        "class Kiwi:\n def tokenize(self, sentences):\n  return [[Token('금', 'NNG'), Token('이', 'JKS'), Token('227', 'SN'), Token('톤', 'NNG')] for s in sentences]\n")
            path = write(tmp, 'script.md', '# 제목\n그림: 아빠가 혼자 식탁에.\n- 모인 금이 227톤.\n')
            env = dict(os.environ, PYTHONPATH=tmp)
            r = subprocess.run([sys.executable, SCAN, path, '--genre', '대본', '--json'],
                               capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 1, r.stderr)
            hits = json.loads(r.stdout)['files'][0]['hits']
            self.assertEqual(sum(h['rule'] == 'R1' for h in hits), 1)
            self.assertFalse(any(h['rule'] == 'P6' for h in hits))

    def test_missing_dependency_keeps_json_valid(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write(tmp, 'script.md', '그렇게 모인 금이 227톤입니다.\n')
            r = subprocess.run([sys.executable, '-S', SCAN, path, '--genre', '대본', '--json'],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            json.loads(r.stdout)
            self.assertIn('낭독 검토 건너뜀', r.stderr)


class ExitCodes(unittest.TestCase):
    def test_red_is_1_clean_is_0(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(run(write(tmp, 'a.md', '결론적으로 좋습니다.\n'), '--genre', '글').returncode, 1)
            self.assertEqual(run(write(tmp, 'b.md', '지표 7개를 기간별로 산출합니다.\n'), '--genre', '글').returncode, 0)

    def test_unscanned_is_2_not_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(run(os.path.join(tmp, 'none.md')).returncode, 2)
            self.assertEqual(run(write(tmp, 'a.docx', '결론적으로')).returncode, 2)
            os.mkdir(os.path.join(tmp, 'empty'))
            self.assertEqual(run(os.path.join(tmp, 'empty')).returncode, 2)

    def test_unknown_genre_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(run(write(tmp, 'a.md', '글'), '--genre', 'ui').returncode, 2)


class GenreGuess(unittest.TestCase):
    def test_proposal_lead_with_inline_markup(self):
        with tempfile.TemporaryDirectory() as tmp:
            heading = '<h1>화상수업 입장 장애 대응</h1>\n'
            diagram = '<h2>학생 화면에 따른 점검 순서</h2>\n<p>수업 목록에 오늘 수업이 보이는가?</p>\n'
            original = '<p>학생이 마지막으로 본 <strong>화면</strong>부터 점검합니다.</p>\n'
            path = write(tmp, '제안서.html', heading + original + diagram)
            result = run(path, '--json')
            self.assertEqual(result.returncode, 0, result.stderr)
            file = json.loads(result.stdout)['files'][0]
            self.assertEqual(file['genre'], '제안서')
            self.assertEqual([(hit['loc'], hit['rule']) for hit in file['hits']], [('2', 'P20')])

    def guess(self, rel, text='본문입니다.\n'):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            write(os.path.dirname(path), os.path.basename(path), text)
            return json.loads(run(path, '--json').stdout)['files'][0]['genre']

    def test_paths(self):
        self.assertEqual(self.guess('발표/대본.md'), '대본')
        self.assertEqual(self.guess('youtube/ep1.md'), '영상')
        self.assertEqual(self.guess('ep1.srt', '1\n00:00:01,000 --> 00:00:02,000\n안녕\n'), '영상')
        self.assertEqual(self.guess('src/messages/ko/a.json', '{"a": "저장"}'), '화면')
        self.assertEqual(self.guess('제안서/content/1장.md'), '제안서')
        self.assertEqual(self.guess('발표/deck.html', '<h1>사업 이해</h1>'), '발표')
        self.assertEqual(self.guess('notes/memo.md'), '글')
        self.assertEqual(self.guess('유튜브/댓글.md'), '댓글')
        self.assertEqual(self.guess('쇼츠/채널 설명.txt'), '댓글')
        self.assertEqual(self.guess('src/댓글.tsx', 'const a = "저장";\n'), '화면')


class JsonShape(unittest.TestCase):
    """다른 프로젝트의 호출이 이 모양을 읽는다."""

    def test_hit_fields_and_line_numbers(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write(tmp, 'c.md', '짧은 줄\n배경은 이렇습니다\n')
            r = run(path, '--genre', '댓글', '--json')
        self.assertEqual(r.returncode, 1, r.stderr)
        hit = json.loads(r.stdout)['files'][0]['hits'][0]
        self.assertEqual(hit['loc'], '2')
        self.assertEqual(hit['sev'], '🔴')
        self.assertEqual(hit['rule'], 'C2')
        self.assertEqual(hit['name'], '머리말')
        self.assertEqual(hit['match'], '배경은')
        self.assertEqual(hit['text'], '배경은 이렇습니다')


class Gate(unittest.TestCase):
    BEFORE = '1년 치 762건에서 0.065초. SFR-002 v1 기준이다.\n'

    def gate(self, after, genre='제안서'):
        with tempfile.TemporaryDirectory() as tmp:
            return run('gate', write(tmp, 'b.md', self.BEFORE), write(tmp, 'a.md', after), '--genre', genre)

    def test_same_facts_pass(self):
        r = self.gate('SFR-002 v1 기준, 1년 치 762건에서 0.065초다.\n')
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_changed_number_fails(self):
        r = self.gate('1년 치에서 0.07초. SFR-002 v1 기준이다.\n')
        self.assertEqual(r.returncode, 1)
        self.assertIn('762건', r.stdout)
        self.assertIn('0.065초', r.stdout)

    def test_new_tell_fails(self):
        r = self.gate('1년 치 762건에서 0.065초를 혁신적으로 달성했다. SFR-002 v1 기준이다.\n')
        self.assertEqual(r.returncode, 1)
        self.assertIn('G-D4', r.stdout)


class ReportGate(unittest.TestCase):
    BEFORE = '## 외울 숫자\n- 표준 18항목, 검사 12규칙\n- 365만 건에서 0.065초\n표준 항목 18개로 맞추고 365만 건에서 0.065초였습니다.\n'

    def gate(self, after):
        with tempfile.TemporaryDirectory() as tmp:
            return run('gate', write(tmp, 'b.md', self.BEFORE), write(tmp, 'a.md', after), '--genre', '보고')

    def test_dropping_a_repeat_passes(self):
        r = self.gate('운행 기록을 표준 항목 18개로 맞추고 규칙 12개로 거릅니다. 365만 건을 넣어도 0.065초였어요.\n')
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_losing_a_value_fails(self):
        r = self.gate('운행 기록을 표준 항목 18개로 맞추고 규칙 12개로 거릅니다. 1년 치를 넣어도 빨랐어요.\n')
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn('0.065', r.stdout)


class CommentGate(unittest.TestCase):
    BEFORE = '10월 27일 외교부 국감에서\n13상자를 보냈거든요\n'

    def gate(self, after, genre='댓글'):
        with tempfile.TemporaryDirectory() as tmp:
            return run('gate', write(tmp, 'b.md', self.BEFORE), write(tmp, 'a.md', after), '--genre', genre)

    def test_dropping_a_date_warns_and_passes(self):
        r = self.gate('13상자를 보냈거든요\n')
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn('10월', r.stdout)
        self.assertIn('27일', r.stdout)

    def test_changed_number_still_fails(self):
        r = self.gate('14상자를 보냈거든요\n')
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn('14', r.stdout)

    def test_new_number_still_fails(self):
        r = self.gate('10월 27일 외교부 국감에서\n13상자를 3번 보냈거든요\n')
        self.assertEqual(r.returncode, 1, r.stdout)

    def test_other_genres_keep_the_strict_gate(self):
        self.assertEqual(self.gate('13상자를 보냈거든요\n', genre='영상').returncode, 1)


class ScreenLabelSeverity(unittest.TestCase):
    """P16: 짚인 표현 목록은 🟡, 형태소 분석으로만 걸린 이름표는 ⚪로 숨기고 개수를 알린다."""

    def scan(self, texts, *options):
        with tempfile.TemporaryDirectory() as tmp:
            path = write(tmp, 'ko.json', json.dumps(dict(enumerate(texts)), ensure_ascii=False))
            return run(path, '--genre', '화면', '--rule', 'P16', *options)

    @unittest.skipIf(scanner.readaloud.tagger() is None, 'kiwipiepy 없음')
    def test_common_labels_are_hidden_but_counted(self):
        texts = ['보이는 칩', '숨긴 칩', '없는 기록이에요', '받는 사람', '듣는 언어', '취소된 회의예요', '자리 비운 시간', '${l}로 통역되는 회의예요']
        data = json.loads(self.scan(texts, '--json').stdout)
        self.assertEqual([h['match'] for h in data['files'][0]['hits']], texts[:3])
        self.assertEqual(data['hidden_p16'], 5)
        self.assertIn('P16 5건 더 있음', self.scan(texts).stdout)
        shown = json.loads(self.scan(texts, '--level', '적극', '--json').stdout)['files'][0]['hits']
        self.assertEqual({h['match'] for h in shown}, set(texts))


class OtherLanguages(unittest.TestCase):
    def test_file_without_korean_is_not_a_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            en = write(tmp, 'en.ts', "export const en = { a: 'Seamlessly join' }\n")
            r = run(en, '--genre', '화면')
            self.assertEqual(r.returncode, 2)
            self.assertIn('한글 문구 없음', r.stderr)
            self.assertEqual(run(tmp).returncode, 2)
            write(tmp, 'ko.ts', "export const ko = { a: '바로 참여' }\n")
            r = run(tmp)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn('검사하지 않은 파일 1개', r.stdout)

    def test_scan_output_says_reading_is_separate(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIn('읽기 검토', run(write(tmp, 'a.md', '본문입니다.\n')).stdout)

    def test_gate_reads_numbers_in_other_languages(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = write(tmp, 'a.ts', "export const en = { a: 'Ends in 5 minutes' }\n")
            b = write(tmp, 'b.ts', "export const en = { a: 'Closes in 5 minutes' }\n")
            c = write(tmp, 'c.ts', "export const en = { a: 'Closes in 3 minutes' }\n")
            d = write(tmp, 'd.tsx', '<p>Closes in 3 minutes</p>\n')
            r = run('gate', a, b, '--genre', '화면')
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertIn('표현 검사 없음', r.stdout)
            self.assertEqual(run('gate', a, c, '--genre', '화면').returncode, 1)
            self.assertEqual(run('gate', a, d, '--genre', '화면').returncode, 2)


class Languages(unittest.TestCase):
    # 2026-12-26 Framiro 회의 화면에서 줄인 것. 끊긴 상대 칸(lost)이 언어마다 「연결 중」과 「다시 연결 중」으로 갈렸다
    KO = "export const ko = { room: { lost: '연결 중', connecting: '입장하는 중', reconnecting: '다시 연결하고 있어요', ends: (n: string) => `${n} 님, 5분` } } as const\n"
    EN = "// it's a comment\nexport const en: typeof ko = { room: { lost: 'Reconnecting', connecting: 'Joining', reconnecting: 'Reconnecting', ends: (n) => `${n}, 5 min` } }\n"
    DE = "export const de = { room: { lost: 'Verbindung wird hergestellt', connecting: 'Verbindung wird hergestellt', reconnecting: 'Wird wiederhergestellt' } }\n"

    def compare(self, files, *options, before=None):
        with tempfile.TemporaryDirectory() as tmp:
            for name, group in (('now', files), ('before', before or {})):
                for rel, text in group.items():
                    path = os.path.join(tmp, name, rel)
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    write(os.path.dirname(path), os.path.basename(path), text)
            extra = ['--before', os.path.join(tmp, 'before')] if before else []
            r = run('langs', os.path.join(tmp, 'now'), '--json', *extra, *options)
            return r, json.loads(r.stdout) if r.stdout else None

    def test_finds_key_read_differently(self):
        r, data = self.compare({'ko.ts': self.KO, 'en.ts': self.EN, 'de.ts': self.DE})
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual([f['key'] for f in data['found']], ['room.lost'])
        self.assertEqual(data['texts']['room.lost']['ko'], '연결 중')
        self.assertEqual(data['missing']['de'], ['room.ends'])

    def test_fixing_one_language_flags_the_rest(self):
        fixed = self.KO.replace("lost: '연결 중'", "lost: '다시 연결 중'")
        r, data = self.compare({'ko.ts': fixed, 'en.ts': self.EN}, before={'ko.ts': self.KO, 'en.ts': self.EN})
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual([(f['kind'], f['key'], f['note']) for f in data['found']],
                         [('고친 언어와 안 고친 언어', 'room.lost', '고침 ko / 그대로 en')])

    def test_json_folders_numbers_and_slots(self):
        r, data = self.compare({'ko/room.json': '{"a": "5분 뒤 끝나요", "b": "{name} 참여"}',
                                'en/room.json': '{"a": "Ends in 3 min", "b": "{user} joined"}'})
        self.assertEqual([(f['kind'], f['key']) for f in data['found']], [('숫자가 다름', 'room.a'), ('들어갈 값이 다름', 'room.b')])

    def test_same_meaning_is_quiet_and_bad_input_is_2(self):
        self.assertEqual(self.compare({'ko.json': '{"a": "저장"}', 'en.json': '{"a": "Save"}'})[0].returncode, 0)
        self.assertEqual(self.compare({'ko.json': '{"a": "저장"}'})[0].returncode, 2)
        self.assertEqual(self.compare({'ko.json': '{"a": "저장"}', 'en.json': '{"a": "Save"}', 'de.json': '{'})[0].returncode, 2)


class CommandLine(unittest.TestCase):
    def test_runs_as_a_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run([sys.executable, '-S', SCAN, write(tmp, 'a.md', '결론적으로 좋습니다.\n'), '--genre', '글'],
                               capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn('읽기 검토', r.stdout)


if __name__ == '__main__':
    unittest.main()
