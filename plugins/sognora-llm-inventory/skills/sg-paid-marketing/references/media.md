# 짧은 로컬 영상 작업

Python 3, ffmpeg, ffprobe를 확인한다. S는 이 스킬의 scripts 절대 경로다. sg가 설치돼 있으면 S="$(sg path sg-paid-marketing)"으로 찾는다. 새 작업 폴더에서 실행한다.

허용된 공개 원본만 분석용으로 확보한다. 접근 제한은 우회하지 않는다. 다운로드가 불가능하면 공개 페이지에서 확인한 범위만 기록한다.

```sh
yt-dlp --ignore-config --no-playlist --no-overwrites -P research -o '%(id)s.%(ext)s' -- "$URL"
python3 "$S/media.py" "$REF" --analyze research/ref01
python3 "$S/media.py" "$DRAFT" --analyze review/v01
```

새 출력 경로마다 facts.json, timeline.csv, sheet-001.jpg부터 생성한다. 시트는 왼쪽 위부터 행 순으로 초당 2장씩 보는 탐색용이다. CSV는 첫 영상 프레임을 0초로 두고 실제 표시 시각을 사용한다. 96×64 회색조 차이 평균은 변화 후보이고 24kHz 모노 RMS는 음량 단서다. 빈칸은 샘플 없음, -inf는 디지털 무음이다. 첫 영상·음성 스트림만 쓰며 음성은 시작 시각 이후 연속으로 가정한다. 긴 영상은 메모리를 고려해 관심 구간으로 나누고 원본 오프셋을 기록한다.

```sh
# 프레임 번호는 0부터 센다. 관심 구간 예시
ffmpeg -n -i "$REF" -vf "select='between(n,130,145)'" -fps_mode passthrough detail-%03d.png
# 동일 규격으로 준비한 무음 컷 목록과 시간축에 맞춘 믹스 사용
ffmpeg -n -f concat -safe 1 -i cuts.txt -i mix.wav -map 0:v:0 -map 1:a:0 -c:v libx264 -pix_fmt yuv420p -c:a aac -movflags +faststart v01.mp4
```

cuts.txt에는 직접 준비한 상대 경로를 재생 순서대로 한 줄씩 file 'shot01.mp4' 형태로 쓴다. 소스의 해상도·시간 기준·코덱을 맞추고 믹스와 전체 영상 길이를 먼저 일치시킨다. 출력 설정은 확인한 상품 규격으로 바꾼다.

## 파일 검사

확인된 상품별 조건만 JSON으로 저장한다. 아래는 도구 예시이며 매체 규격으로 사용하지 않는다.

```json
{"width":1080,"height":1920,"video":["h264"],"audio":"aac","max_duration":15,"max_bytes":50000000}
```

`python3 "$S/media.py" v01.mp4 --check placement.json`은 facts의 키를 정확히 비교한다. 배열은 허용값 중 하나, 숫자는 min_ 또는 max_ 접두어로 경계를 포함한다. duration은 컨테이너 초, fps는 평균, width와 height는 회전 전 픽셀이다. 빈 조건과 알 수 없는 키는 오류다. 종료값과 failed를 함께 본다. 통과는 입력 조건에 한한다. 컨테이너 상세 형식, 가변 프레임, 회전·표시 비율, 음향, 안전 영역과 심사는 별도로 확인한다.
