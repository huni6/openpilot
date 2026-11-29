# 당근웹 새 디자인 · 당근비전 C3 new ui · 3D 뷰 (cluster_egpu)

2026-11-29. WIP-FR(leehyuk1108/carrotpilot)의 `ca3a40ea`를 기준으로 당근웹 전체를 이 브랜치로 옮겼다. 원격 접속(hyuklee.cc)은 넣지 않았다.

## 무엇이 바뀌나

- **설정**: 이름 왼쪽·값 오른쪽 한 줄 목록. 행을 누르면 아래에서 값 조절 창이 올라온다(큰 −/+, 눈금자, 한 번에 1·5·10, 기본값 되돌리기, 변경 기록). 설정 홈에 '바꾼 설정' 카드, 즐겨찾기, 묶음 타일이 있다.
- **도구·로그·디바이스 탭**: 같은 디자인. 도구 > 바로 가기에 '화면 테마'(자동·라이트·다크)가 있다.
- **글꼴**: Wanted Sans를 콤마가 직접 내려준다(인터넷 불필요).
- **주행 탭 당근비전**: C3 "new ui 1"(v10-nui) 모양. 아래 HUD에 속도·SET·차간·LFA·APN·원형 핸들·방향지시등, BSM 빛번짐, 차선과 경로 색 규칙, 비인게이지 때 회색 영상이 나온다.
- **3D 뷰**: 주행 탭 대기 화면의 '3D 뷰 시작'. 그리기는 보는 기기가 하고, 콤마는 `/ws/viz`로 상태만 보낸다.

## 이 브랜치에 맞춘 것

| 항목 | 내용 |
|---|---|
| 당근비전 켜기 | 이 브랜치에는 `CarrotVisionEnabled`가 없다. 영상은 `DisableDM = 2`일 때만 나오므로(영상 서버가 그때만 실행됨), 서버가 이 값을 DisableDM으로 계산해 준다. 꺼져 있으면 "DisableDM을 2로 바꾼 뒤 재부팅하면 켜집니다"가 뜬다. |
| 영상 요청 | 새 당근비전은 WIP-FR 전용 영상 서버(`carrot_webrtcd`)용 필드를 같이 보낸다. 이 브랜치의 `webrtcd`는 모르는 필드가 오면 거부하므로, 당근웹 서버가 `sdp`, `cameras`, `bridge_services_in/out`만 넘긴다. |
| 무게중심 비율 | 기존대로 0이면 차량 값을 따른다. 저장·복원·프로필·초기화 모두 차량 값과 같으면 0으로 저장한다. 차량을 인식하기 전에는 항목이 보이지 않는다. |
| eGPU 모델 | 이 브랜치의 eGPU 모델 선택(모델 목록, 차단된 모델 재검증 예약)을 그대로 쓴다. 설정 > 디바이스 > 'eGPU 모델' 칸에서 고른다. 도구 탭 eGPU 카드의 버튼은 '모델 바꾸기'(그 칸으로 이동)다. 컴파일 재시작 기능은 없다. |
| 실시간 전송 | 주행 화면 상태는 `/ws/compact_state` 하나로 받는다. 이를 위해 `selfdrive/carrot/realtime`의 `transports/raw_ws.py`, `raw_runner.py`, `raw_services.py`를 함께 옮겼다. 원생(Cython) 인코더는 빌드하지 않고 파이썬 인코더를 쓴다. `carrotNavi`는 이 브랜치 cereal에 없어 실시간 서비스 목록에서 뺐다. |
| 경로 | 코드가 저장소 바로 아래에 있는 구조라 `openpilot.cereal` → `cereal`, 상위 폴더 계산(`parents[N]`), 카메라 진단의 프로세스 이름(`encoderd --stream`, `system.webrtc.webrtcd`)을 맞췄다. |
| C3 new ui 아이콘 | `selfdrive/assets/icons/v10_nui/` 15개를 같이 넣었다. |
| 업데이트 설명 | `selfdrive/carrot/update_notes.json`(비어 있음)을 두었다. 도구 > 업데이트에 받을 커밋의 한국어 설명이 나오는 기능이 있다. |

## 넣지 않은 것 (이 브랜치에 뒤받침이 없음)

- 주행 평가(튜닝 조언): WIP-FR 조향 제어기를 써서 시뮬레이션한다.
- 내부 모델 즉시 전환: WIP-FR의 모델 로더가 필요하다. 이 브랜치는 eGPU 모델 선택을 쓴다.
- My Traverse 키(Wayon 키): 트래버스 전용.
- 블루투스 리모컨: 버튼을 읽는 프로세스가 이 브랜치 manager에 없다.
- 도구의 '지도 검색' 바로 가기: 지도를 그리는 프로세스(mapsd)가 없다. `/navigation` 페이지 자체는 남아 있다.
- xiaoge(ONNX BSD·차선) 프록시와 그 설정 확장.
- 원격 접속(hyuklee.cc).

## 같이 들어온 새 파일

- 서버가 쓰는 모듈: `common/{async_process,egpu_diagnostics,reboot,rebuild_request,repo_update,fcw_warning_test}.py`, `selfdrive/car/openpilot_toggle.py`, `selfdrive/carrot/{cruise_gap,web_upload}.py`, `selfdrive/carrot/realtime/compact_state.py`, `selfdrive/navigation/{__init__,preview,provenance,helpers}.py`. 차량 제어 코드는 바꾸지 않았다.
- 당근웹 사용자 상태(웹 설정, 즐겨찾기, 프로필 등)는 `/data/carrot/state`에 둔다. 처음 시작할 때 예전 위치(`/data/openpilot/selfdrive/carrot/data/state`)에서 없는 파일만 한 번 복사한다.

## 기기 반영

- 웹·서버·파이썬 모듈만 바뀌었다. 빌드 파일(`params_keys.h`, SConscript)은 그대로다.
- 콤마 재부팅 한 번이면 된다(carrot_server는 manager가 띄운다).
- 처음 열 때 브라우저가 옛 파일을 들고 있으면 새로고침한다.

## 검증

- 맥 서버 시험: `selfdrive/carrot/server/tests` 364개 통과. 맥에 없는 원생 msgq·Params는 시험용 자리 표시로 대신했다(배포물 아님).
- 맥 웹 시험: 899개 중 897개 통과. 1개는 원생 인코더가 없어 건너뛰고, 1개(`ar_projection_golden`)는 파이썬 실행 환경이 필요해 WIP-FR에서도 맥에서 실패한다.
- 웹 빌드: `build.mjs` 결과가 커밋된 산출물과 똑같이 재현된다.
- 맥 화면: 이 브랜치 서버를 맥에서 띄워(가짜 Params에 EV6 차량 정보) 설정 홈·묶음·값 조절 창, 도구, 디바이스 > eGPU 모델, 3D 뷰 연결 화면을 확인했다. 트래버스 주행 기록을 대시캠 재생으로 틀어 C3 new ui HUD와 아이콘이 그려지는 것도 확인했다.
- WIP-FR에서 설정 목록 내용(나브디·GM·차량 무게 등)이나 WIP-FR 전용 모듈을 검사하던 시험은 이 브랜치와 맞지 않아 뺐다.

검증 못 한 것: EV6 실기기, 실시간 주행 영상(webrtc), 폰 실기기 화면과 성능, 실제 eGPU 상태 응답.
