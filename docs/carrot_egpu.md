# eGPU 큰 모델 (최신 당근에서 이식)

ajouatom carrot-wip(2026-11-17, `2b202df1`)의 USB eGPU 지원을 이 브랜치(6월 당근 구조)에 옮긴 것이다.
콤마 내장 GPU 모델은 그대로 두고, 조건을 갖춘 eGPU가 연결돼 있으면 고른 큰 모델을 eGPU에서 돌린다.

## 고를 수 있는 모델

| 모델 | 비고 |
|---|---|
| N16 Nav (기본) | 원본은 내비 입력(NOO)을 쓰지만, 이 브랜치에는 내비 입력 경로가 없어 지도·안내 입력이 0이다. 일반 주행 모델로 동작한다. |
| Flip Flop | 젯슨에서는 MD v3와 같은 ONNX를 쓰고, eGPU용은 별도 패키지 |
| Light speed | |
| Light speed 2 | |
| Fairy Tale | 콤마 메인 11/22(PR #39415). 이 브랜치에서 추가. 아래 참고 |
| e0623b24 | 콤마가 11/19에 메인에 올렸다가 1분 반 만에 되돌린 모델. 이 브랜치에서 추가. 아래 참고 |
| Mountain Dew | 콤마 메인 10/10(PR #39047). MD v3의 앞 버전. 이 브랜치에서 추가. 아래 참고 |
| Train Track | 콤마 PR #39106(10/17)의 모델. 메인에 합쳐지지 않고 PR이 닫혔다. 이 브랜치에서 추가. 아래 참고 |
| Springbock | 콤마 메인 12/09(PR #39609). 이 브랜치에서 추가. 아래 참고 |
| Impala | 콤마 PR #39613(12/10 기준 열려 있음)의 모델. 이 브랜치에서 추가. 아래 참고 |
| Warthog | 콤마 PR #39552의 모델. 메인에 합쳐지지 않고 PR이 닫혔다. 이 브랜치에서 추가. 아래 참고 |

MD v3는 원본에서 은퇴했다. 목록에는 안 나오고, 예전에 받아 둔 파일은 오프로드일 때 자동으로 지운다.

### Fairy Tale · e0623b24 (2026-12-07 추가, 이 브랜치만)

- **출처:** 콤마가 eGPU용으로 컴파일해 LFS(허깅페이스 `commaai/openpilot-lfs`)에 올린 PKL을 그대로 쓴다. 다시 컴파일하지 않았다.
  - Fairy Tale: 콤마 `af90646a`, 체크포인트 `3f1a78e6…/32768`, PKL `e62c2ae9…`(764,592,225바이트), ONNX `be6030a8…`
  - e0623b24: 콤마 `d739e474`(바로 `03fd773f`로 되돌림, 이유 미기재), 체크포인트 `e0623b24…/32768`, PKL `16882f16…`(764,592,225바이트), ONNX `bc125a9a…`
- **런타임:** 두 PKL 모두 Light speed 2와 같은 tinygrad `ec91b74b`로 컴파일돼 있어 Light speed 2 런타임(`96c6ecc9…`)을 그대로 쓴다. USB 대기·복사 방식 등 런타임 해시로 정해지는 동작도 Light speed 2와 같다.
- **입출력:** 콤마 ONNX 메타데이터와 PKL 내부 메타데이터 모두 Light speed 2와 입력 이름·크기, 출력 구분(18452칸)이 같다. 내비 입력은 없다.
- **파일 위치:** 원본 서버에 없는 모델이라 `leehyuk1108/carrotpilot` 깃허브 릴리스(`egpu-fairy-tale-e62c2ae9`, `egpu-e0623b24-16882f16`)에 PKL, `precompiled.json`, Light speed 2 런타임 사본, `manifest.json`을 올렸다.
- **eGPU 전용:** 젯슨용 서명 패키지는 원본 관리자 키가 필요해 만들지 않았다(`jetson_release` 없음). 이 브랜치의 젯슨 연결은 이 목록을 쓰지 않는다.
- 콤마는 12/02에 메인에서 큰 모델을 임시로 껐다(PR #39550, 이유 미기재). 그때 메인의 큰 모델이 Fairy Tale이었다.

### Mountain Dew · Train Track (2026-12-07 추가, 이 브랜치만)

- **출처:** Fairy Tale과 같이 콤마가 LFS에 올린 eGPU용 PKL을 그대로 쓴다.
  - Mountain Dew: 콤마 `6f4c0faf`(PR #39047, 10/10 메인 합류), 체크포인트 `8d736683…/12864`, PKL `256f2178…`(799,942,179바이트), ONNX `87fe86ca…`
  - Train Track: 콤마 PR #39106의 `e46b35b0`, 체크포인트 `6b5b705f…/12800`, PKL `965bc2f7…`(799,941,965바이트), ONNX `ceb38c59…`. 이 PR은 활동이 없어 자동으로 닫혔고 메인에 들어간 적이 없다. 콤마 CI의 모델 재생 시험은 돌았다.
- **런타임:** Mountain Dew는 tinygrad `d3f09c9b`로 컴파일돼 N16 런타임(`90970e01…`)을, Train Track은 `02e69816`이라 Flip Flop 런타임(`c7c58622…`)을 그대로 쓴다. 런타임 해시로 정해지는 동작도 각각 N16·Flip Flop과 같다.
- **입출력:** 고정 런타임으로 PKL을 열어 보면 입력 이름·크기, 상태 되먹임, 출력 구분(18452칸)이 Flip Flop·Light speed 2와 같다. 내비 입력은 없다. ONNX 메타데이터의 체크포인트와 출력 구분도 PKL과 일치한다.
- **파일 위치:** 릴리스 `egpu-mountain-dew-256f2178`, `egpu-train-track-965bc2f7`. eGPU 전용(`jetson_release` 없음)인 것도 Fairy Tale과 같다.

### Springbock · Impala · Warthog (2026-12-11 추가, 이 브랜치만)

- **출처:** 다른 추가 모델처럼 콤마가 eGPU용으로 컴파일해 올린 PKL을 그대로 쓴다. 다시 컴파일하지 않았다. 콤마가 12월에 LFS 저장소를 허깅페이스 버킷(`commaai/openpilot-lfs`, 주소 `huggingface.co/buckets/commaai/openpilot-lfs/resolve/sha256/<oid>`)으로 옮겨 거기서 받았다.
  - Springbock: 콤마 `83fa09bf`(PR #39609, 12/09 메인 합류), 체크포인트 `96459b27…/32768`, PKL `165e00a3…`, ONNX `833d8f96…`
  - Impala: 콤마 PR #39613의 `ac0f90eb`, 체크포인트 `c5a2b4de…/24576`, PKL `449d3c61…`, ONNX `4372a461…`
  - Warthog: 콤마 PR #39552의 `8c01fe6b`(메인에 합쳐지지 않고 닫힘), 체크포인트 `f835f455…/24576`, PKL `9160ccee…`, ONNX `4eca9a82…`
  - PKL은 셋 다 764,648,487바이트다. 각 커밋의 LFS 포인터와 받은 파일의 sha256·크기가 일치한다.
- **런타임:** 셋 다 tinygrad `9ae5c0bd`로 컴파일돼 새 런타임(`f0660608…`)을 만들었다. 다른 고정 런타임과 똑같이 `git archive 9ae5c0bd tinygrad examples/openpilot LICENSE`의 파일만 이름순·시각 0·소유자 0으로 묶은 것이다(같은 방법으로 묶으면 Light speed 2 런타임 `96c6ecc9…`가 바이트까지 똑같이 나온다).
- **코드 수정:** `9ae5c0bd`에서 두 곳이 바뀌어 맞췄다. 옛 런타임은 원래 경로를 그대로 쓴다.
  - `lower_and_compile`이 `tinygrad.engine.realize`에서 `tinygrad.codegen.compile`로 옮겨졌다(내용은 같음). `prepare_jit`가 옛 위치에 없으면 새 위치에서 가져온다.
  - 입출력 복사 캡처가 `Tensor.export`·`Tensor.compile`과 인자 6개짜리 `CapturedJit`로 바뀌었다. `compile_copy`가 `Tensor.export`가 있으면 콤마 `83fa09bf` modeld와 같은 방식으로 만든다.
  - 리눅스에 libtcc가 있으면(`TCC_PATH` 또는 `/usr/lib/libtcc.so` 등) `9ae5c0bd`는 USB 호스트 프로그램을 `CPU:TCC`로 컴파일하려 한다. 그런데 PKL에 든 호스트 코드는 LLVM IR이라 C 컴파일러로는 안 된다. 그래서 워커가 이 런타임일 때만 `HCQ_RUNTIME_DEV=CPU:LLVM`을 정한다(`egpu_usb_wait.host_compiler_env`). 옛 런타임은 기본값이 이미 LLVM이거나(Light speed 계열) 변수 형식이 달라서(N16 `90970e01`은 `CPU`) 건드리지 않는다. 기기의 AGNOS에 libtcc가 있는지는 확인하지 못했다.
- **런타임 해시로 정해지는 동작:** 새 런타임을 검증된 USB 런타임 목록과 복사 캡처 목록에 넣었다. `ec91b74b`(Light speed 2)와 비교해 USB 대기(`AMDDevice.sleep_timeout_ms`, `USBIface.sleep`), 신호 대기 루프, USB 링크 오류 단어(호스트 40번째 바이트)와 `failed with`·`Device hang detected` 문구, AMD 펌웨어 목록이 같다.
- **입출력:** 새 런타임으로 PKL을 열어 보면 입력 이름·크기, 상태 되먹임, 출력 구분(18452칸)이 Light speed 2·Train Track과 같고, PKL 안의 체크포인트가 ONNX 메타데이터와 일치한다. 내비 입력은 없다.
- **파일 위치:** 릴리스 `egpu-springbock-165e00a3`, `egpu-impala-449d3c61`, `egpu-warthog-9160ccee`. eGPU 전용(`jetson_release` 없음)이다.

### 모델별 런타임 고정 (2026-12-11)

`catalog.json`의 모든 모델에 `egpu_runtime_sha256`을 넣었다. 그전에는 목록이 PKL 해시만 고정하고, 어떤 런타임을 풀지는 모델 서버의 `precompiled.json`이 정했다. 그래서 릴리스의 `precompiled.json`과 런타임을 같이 잘못 바꾸면 맞는 PKL과 안 맞는 런타임이 함께 설치될 수 있었다(예: Springbock PKL을 Light speed 2 런타임으로 열면 `NativeInfo`가 없어 실패). 이제 목록에 있는 모델은 `precompiled.json`의 런타임 해시가 목록 값과 다르면 설치 검증에서 거부한다. 목록 밖 모델(직접 지정한 매니페스트)은 예전처럼 검사하지 않는다.

| 런타임 | 쓰는 모델 |
|---|---|
| `90970e01…` (N16) | N16, Mountain Dew |
| `c7c58622…` (Flip Flop) | MD v3(은퇴), Flip Flop, Train Track |
| `cb9bf2cf…` | Light speed |
| `96c6ecc9…` (`ec91b74b`) | Light speed 2, Fairy Tale, e0623b24 |
| `f0660608…` (`9ae5c0bd`) | Springbock, Impala, Warthog |

값은 2026-12-11에 각 모델의 공개 `precompiled.json`에서 읽은 것이다. 이미 설치된 파일과 맞으므로 다시 받지 않는다. 다만 검증 대상 코드가 바뀌어서, 업데이트 뒤 첫 시동 때 시작 검증은 한 번 다시 돈다.

### 넣지 않은 큰 모델

- 9~10월 콤마의 첫 eGPU 모델(#38930), retargetable(#38933), Cinque v3(#38932), ResAction(#39037), 되돌린 Mountain Dew(#39045): 우리 런타임 4종과 tinygrad가 달라 새 런타임을 만들어야 한다. 실제 eGPU로 확인할 수 있을 때 다시 본다.
- Fairy Tale 2(PR #39490, 열린 PR): Springbock과 같은 tinygrad `9ae5c0bd`라 위 새 런타임으로 넣을 수 있다. 이번 요청 대상이 아니어서 넣지 않았다.
- MD v3: Flip Flop과 체크포인트가 같아 은퇴 상태 그대로 둔다. 재컴파일 PR(#39176 등)도 Flip Flop과 같은 가중치라 넣지 않는다.
- Cheddar 계열: 콤마 내장 GPU용 작은 모델이라 eGPU 목록 대상이 아니다. 대신 아래 '콤마 내장 모델 고르기'에서 고른다.

## 콤마 내장 모델 고르기 (2026-12-16, 이 브랜치만)

WIP-FR(leehyuk1108/carrotpilot `09d3d0a3`~`fedd650e`)의 내장 모델 선택을 옮겼다. 당근웹 → 도구 → **주행 모델** 카드에서 고른다.
eGPU 모델로 달릴 때는 여기서 고른 모델이 eGPU가 끊기거나 오류를 낼 때 넘어갈 대기 모델이 되고, eGPU가 없으면 이 모델로 달린다.

| 모델 | 출처 | ONNX | 방식 |
|---|---|---|---|
| CD210 = WMI V12 (기본) | 이 브랜치에 들어 있는 모델 | `f73a9e53…`, 60,792,584 B | 기존 큐 방식 |
| Cheddar (실험) | 콤마 #39255(`b3ab22ef`, 11/17), 체크포인트 `26ada517…/16384` | `350a47ea…`, 69,671,018 B | 상태 큐(#38916, 32프레임) + action 머리 |
| Scarab (실험) | 오픈파일럿 1.0(`5df3948e`, 12/15), #39636에서 Crumbly Cheddar 이름만 바꿈 | `586696c9…`, 69,699,274 B | Cheddar와 같음 |

- 받는 곳: 콤마의 Hugging Face LFS 버킷(`huggingface.co/buckets/commaai/openpilot-lfs/resolve/sha256/<해시>`). 크기·해시를 고정해 확인한다.
- 흐름: 고르면 `internal_model_manager`(시동 꺼짐에서만 도는 프로세스)가 받기 → 입출력 규격 확인 → 콤마 GPU 컴파일(10~20분)을 하고, 시동을 켜면 멈췄다가 주차하면 이어 간다. 다음 시동의 modeld가 컴파일 결과를 쓴다.
- 기본 모델로 돌아가는 경우: 빌드가 바뀌었거나(다시 컴파일), 카메라가 다르거나, 불러오기 실패, 주행 중 오류·유한하지 않은 출력, 두 번 연속 비정상 시작. 카드에 이유가 나오고, 다시 적용하면 한 번 더 시도한다.
- 바꾸기는 오픈파일럿이 주행 상태가 아닐 때(`IsOffroad`, 비인게이지)만 된다. 상태를 못 읽으면 막는다. 시동은 켜졌지만 과열·운전자 카메라 화면 등으로 오픈파일럿이 아직 시작하지 않은 동안에도 바꿀 수 있고, 그때는 그 시동에서 오픈파일럿이 시작할 때부터 쓰인다(이미 도는 modeld는 바꾸지 않는다). WIP-FR의 즉시 전환(디스인게이지 때 바로 바꾸기)과 WMI V11 패치 모델은 옮기지 않았다.
- 준비 중에 다른 모델로 바꾸면 하던 받기·컴파일을 멈추고 새 선택으로 넘어간다. 비정상 시작 횟수와 막힘은 컴파일 산출물 하나에 붙는다: 다시 컴파일한 산출물(빌드 변경 뒤 등)은 새로 시도하고, 같은 산출물이면 카메라 불일치 같은 일시적 문제를 거쳐도 다시 적용할 때까지 막혀 있다. 불러오기 실패로 막힌 모델을 다시 적용하면 컴파일부터 다시 한다.
- 카메라 프레임이 빠진 뒤의 프레임에서도 상태 큐 모델은 정책까지 돌려 기록(영상·desire·특징)을 이어 간다(업스트림 1.0과 같음). 발행만 건너뛴다.
- eGPU 대기 모델 예열 때 카메라 프레임을 못 받으면 고른 모델을 막지 않고 eGPU도 그대로 쓴다. 예열 중 모델 자체 오류만 막는다.
- 조향: Cheddar·Scarab은 action 머리가 있어 eGPU action 모델과 같은 기존 처리(`action[0]/max(1, v)²`, LatSmoothSec 부드럽게 하기)를 쓴다. 오픈파일럿 1.0은 나누는 값이 `max(2.5, v)²`이지만 조향 수식이라 바꾸지 않았다.
- 상태 큐 모델 컴파일은 `compile_modeld_state.py`(이 브랜치의 `compile_modeld.py` API에 맞춰 새로 씀)가, QCOM 큰 셰이더 회피(상수 인덱스 32개 넘는 Gather를 원-핫 행렬곱으로, 사설 메모리 큰 커널은 최적화 끄기)는 `compile_internal.py`가 맡는다.

## 필요한 장비 (꽂기만 해서 되는 조건)

- GPU: AMD **RX 9060 / 9060 XT (gfx1200)** 만. RX 9070 계열(gfx1201)은 미리 컴파일된 패키지가 없어 안 된다.
- USB 브리지: tinygrad 전용 펌웨어가 들어간 ASM2464 브리지(USB ID `ADD1:0001` 또는 `3801:0001`, 제품 문자열 `custom`/`AS2462` 계열).
  일반 USB4/썬더볼트 eGPU 케이스(`174C:2464` 등 순정 펌웨어)는 그대로는 안 된다.
- 연결: 콤마가 USB 호스트여야 하고 5Gbps 이상(SuperSpeed)으로 잡혀야 한다. 같은 포트로 젯슨(Jetlink, 콤마가 장치 쪽)과 동시에 쓸 수는 없다.
- 전원: GPU에 별도 12V. 브리지가 USB로 보여도 GPU 전원·PCIe 링크가 준비됐다는 뜻은 아니다.
- 인터넷: 모델을 처음 쓸 때만 필요(모델 약 0.8GB, 런타임 약 2MB, GPU 펌웨어 약 2MB). 모델 서버(`upload.shind0.synology.me`)와,
  이 브랜치에서 추가한 Fairy Tale·e0623b24·Mountain Dew·Train Track·Springbock·Impala·Warthog는 깃허브 릴리스(`github.com`, 받을 때 넘겨지는 `release-assets.githubusercontent.com`)와,
  AGNOS 18.4처럼 OS 펌웨어가 런타임과 다를 때는 펌웨어 원본(`gitlab.com` linux-firmware)에도 접속할 수 있어야 한다.

## 쓰는 법

1. 당근웹 → 설정 → 기기 → **eGPU 모델**에서 다음 부팅 모델을 고른다.
2. eGPU를 연결하고, 주차한 채 시동을 켜 GPU에 전원을 넣고, 인터넷을 연결한 뒤 콤마를 재부팅한다.
3. 부팅 화면에서 모델·전용 런타임·GPU 펌웨어를 받아 해시를 검증하고, eGPU에서 시험 계산을 한 번 한다.
4. 이후 시동부터는 인터넷 없이 eGPU로 주행 모델을 돌린다.

- **처음에는 연결한 채로 재부팅해야 한다.** 콤마가 켜진 뒤에 처음 꽂으면 그 부팅에는 받기를 시작하지 않는다. 연결 이력이 생긴 뒤에는 백그라운드에서도 받는다.
- 받기 실패, 영구 검증 실패, eGPU 미연결이면 그 부팅은 내장 모델로 달린다. 받기는 백그라운드에서 30초마다 다시 시도한다.
- 시험 계산이 GPU 전원 없음·일시적 USB 오류로 실패하면 모델을 막지 않고 미룬다. 같은 부팅에서 modeld가 eGPU를 다시 시도하고, 그래도 안 되면 내장 모델로 간다.
- 주행 중 eGPU가 끊기거나 오류가 나면 내장 모델로 넘어간다(새 카메라 프레임부터). 정상 로드 뒤의 USB·시간 초과 오류에 한해 10/30/60초 간격으로 최대 세 번 다시 붙이고, 정차하거나 핸들을 잡았을 때 eGPU로 돌아간다. 시작할 때부터 eGPU 로딩에 실패한 부팅은 재연결하지 않는다.
- 파일은 `/data/media/0/carrot/models`에 저장한다.

## 콤마 화면 표시 (온로드)

원본 당근처럼 eGPU 상태를 배지로 띄운다. comma 3·3X는 실험 모드 버튼 왼쪽(젯슨 배지는 그 왼쪽), comma 4는 오른쪽 위다.
comma 4에서 `NewUi` 1(Wayon)·2(시계)·3(로봇 얼굴)을 켜도 오른쪽 위에 뜬다(`docs/new_ui.md`, `docs/robot_face.md`). 시계에서는 오른쪽 위 눈금 몇 개를 가린다.
eGPU 연결 이력·설치 상태·실행 상태가 없으면 배지를 그리지 않는다.

| 배지 | 색 | 뜻 |
|---|---|---|
| eGPU | 초록 | eGPU가 주행 모델을 돌리는 중 |
| eGPU | 노랑 | eGPU 모델 로딩 중 |
| eGPU | 흰색 | 설치돼 있고 대기 |
| eGPU | 주황 | eGPU는 보이지만 선택 모델이 아직 설치 안 됨 |
| eGPU ERROR | 빨강 | 시작·실행 실패, 내장 모델로 주행 |
| eGPU SETUP / NET / CLOCK | 노랑 | 내려받기·설치 중 / 네트워크 대기 / 시계 대기 |
| eGPU NEXT | 흰색 | 설치 끝, 다음 시동부터 사용 |
| eGPU FILE | 빨강 | 이전 실패로 모델 차단 |
| eGPU RETRY / READY | 노랑 / 흰색 | 주행 중 재연결 시도 / 재연결 준비됨 |

## 순환 상태 두 버퍼 (2026-12-11)

- 모델은 매 프레임 지난 기록(`state_*` 입력)을 읽고 다음 기록(`next_state_*` 출력)을 낸다. 전에는 콤마 원본(#38926)을 따라
  출력 자리를 입력 버퍼 그 자체로 두어서, 모델이 아직 읽는 기록을 덮어쓸 수 있었다. 콤마는 이 때문에 콤마 4에서 기록 줄이
  가끔 빠지고(차선 변경 신호 줄이 빠지면 모델이 차선 변경을 취소하고 되돌아감) 이를 #39534(12/08)에서 고쳤다.
- 이제 `generic_model_runtime.py`가 상태마다 버퍼를 두 개 두고, 추론이 끝나면 읽던 것과 쓴 것을 바꾼다(`advance_state`,
  `local_gpu_warp.py`도 같음). 출력이 비정상이면 전처럼 마지막 정상 기록으로 되돌린다.
- 근거: 모델 PKL은 처음부터 입력과 출력 버퍼를 따로 두고 컴파일됐고(`examples/openpilot/compile_onnx.py`), 런타임 4종의 JIT는
  매 호출 넘긴 버퍼를 그대로 쓴다. 맥에서 런타임 4종의 tinygrad(Metal)로 같은 모양의 작은 모델을 만들어 400프레임 동안
  버퍼를 바꿔 가며 돌렸더니 기록·출력·복구·초기화가 모두 맞았다. 옛 방식의 줄 빠짐은 맥에서는 재현되지 않았다(콤마 실측이 근거).
  나중에 넣은 `9ae5c0bd` 런타임(Springbock 등)에서도 같은 시험과 입출력 복사·워프 컴파일 시험을 통과했다.
  eGPU 실기기에서는 확인하지 못했다.

## AGNOS 와 GPU 펌웨어

이 브랜치는 이제 원본과 같은 AGNOS 19.8-carrot-bt1을 쓴다(`docs/agnos_19_8.md`). 19.8의 `/lib/firmware/amdgpu`에는
런타임 4종이 고정한 RX 9060 XT 펌웨어 8개가 해시까지 똑같이 들어 있다.

그래도 설치할 때 펌웨어 8개를 검증해 `precompiled/<모델 해시>/amdgpu-firmware/`에 따로 저장하고(`selfdrive/modeld/egpu_firmware.py`),
워커는 저장본을 쓴다. AGNOS 18.4처럼 압축 헤더에 원래 크기가 없거나 버전이 다른 OS 펌웨어에서도 eGPU 시작이 막히지 않게 하기 위해서다.
펌웨어 8개가 기록된 해시와 맞아야 '설치됨'으로 본다. 저장본이 손상되면 다음 설치 확인이나 워커가 다시 받아 고친다.
`cb78f7b0`에서 펌웨어 압축 오류로 차단된 모델은 다음 재부팅 때 한 번 자동으로 다시 검사한다.

## 검증한 것과 못 한 것

- 맥: 원본 eGPU 테스트(이 브랜치에 맞게 조정)와 펌웨어 테스트, 당근웹 API 테스트. 실제 서버에서 Light speed 2 설치 전체(받기·해시·런타임·펌웨어·설치 판정).
- AGNOS 19.8 콤마(읽기만): 펌웨어 8개 해시가 런타임 4종과 일치, comma 사용자가 root 그룹이라 `/dev/bus/usb` 쓰기 가능, libusb·LLVM 존재.
- 못 함: eGPU를 꽂은 실기기 동작(로드·추론·전환·재연결), 이 브랜치를 19.8 기기에 올린 실제 부팅, 실제 주행.
- Fairy Tale·e0623b24·Mountain Dew·Train Track(맥): 공개된 깃허브 릴리스 주소에서 로그인 없이 실제 설치 흐름(모델 받기·해시·`precompiled.json` 검증·런타임 풀기·GPU 펌웨어 받기·설치 판정)을 처음부터 끝까지 돌렸다(모델마다 약 1분 반). 고정 런타임으로 PKL을 열어 입력 형식 검사와 체크포인트 일치도 확인했다. 받다가 끊긴 뒤 이어받기는 깃허브 응답(206)만 확인했고, eGPU에서의 실제 추론과 주행은 못 했다.
- Springbock·Impala·Warthog(맥, 2026-12-11): 같은 실제 설치 흐름을 공개 릴리스 주소로 처음부터 끝까지 돌려 셋 다 설치 판정까지 통과했고 새 런타임(`f0660608…`)이 풀렸다(모델마다 약 1분 반). 새 런타임으로 PKL을 열어 입력 형식·체크포인트를 확인했고, 맥 Metal에서 이 런타임의 입출력 복사 캡처·`prepare_jit`·워프 컴파일·상태 두 버퍼를 시험했다. eGPU에서의 실제 추론과 주행은 못 했다.

- 콤마 내장 모델 고르기(맥, 2026-12-16): Cheddar·Scarab ONNX를 실제 주소에서 받아 해시·크기·체크포인트를 맞췄고, 입출력 규격 검사를 통과했다. 맥 CPU에서 `compile_internal.py state`로 두 모델을 컴파일(각 약 15초)한 뒤 modeld의 실제 `ModelState`로 불러 12프레임(차선변경 desire 펄스, 프레임 누락 2번 포함, 상태 이어 받기)을 onnxruntime과 비교해 최대 상대 오차 0.35%(tinygrad와 onnxruntime 자체 차이와 같은 수준)였다. Codex 교차검토 2차까지(지적 9건+7건)를 반영했다. modeld 시험 597개(내장 모델 시험 포함), API 시험, 웹 시험 통과. 못 함: 콤마 GPU(QCOM)에서 이 브랜치 tinygrad로 컴파일(WIP-FR tinygrad로는 트래버스에서 Scarab 389초 컴파일 확인), 실기기 선택·주행.

## 바뀐 곳

- `selfdrive/modeld/`: `big_model*.py`, `precompiled_*.py`, `egpu_*.py`, `generic_model_runtime.py`, `local_gpu_warp.py`,
  `internal_model_warmup.py`, `output_validation.py`, `model_library.py`, `model_join.py`, `model_catalog/`,
  `egpu_prepare.py`·`egpu_firmware.py`(새로 작성)
- `selfdrive/modeld/modeld.py`: eGPU 시작, 실패 시 내장 모델 전환, 백그라운드 재연결
- `selfdrive/modeld/helpers.py`: eGPU 감지, 설치 경로
- `common/big_model_catalog.py`, `common/egpu_recovery_status.py`, `common/params_keys.h`(`UsbGpu*` 4개 추가)
- `selfdrive/selfdrived/selfdrived.py`: 첫 eGPU 로딩 중에는 레이더·통신 오류 대신 "System Initializing"으로 인게이지만 막음
- `launch_chffrplus.sh`: 부팅마다 모델 선택 고정, eGPU가 있으면 설치·검증, 백그라운드 받기
- 당근웹: `/api/egpu/model*` API와 기기 설정의 eGPU 모델 패널(`js/pages/egpu.js`)
- 내장 모델 고르기: `selfdrive/modeld/internal_model*.py`, `compile_internal.py`, `compile_modeld_state.py`, `modeld.py`(`ModelState` 상태 큐·`create_internal_model`·상태 기록), `system/manager/process_config.py`(`internal_model_manager`), 서버 `features/internal_model.py`, 웹 `src/features/tools/internal_model.js`·`styles/internal_model.css`·`index.html` 카드
- 콤마 화면: `selfdrive/ui/ui_state.py`(1초마다 상태 읽기), `selfdrive/ui/onroad/egpu_badge.py`, C3·C4 `hud_renderer.py`(C4는 `draw_egpu_status`)
