# eoneflow 개발 문서

eoneflow는 YAML로 정의한 process/step DAG를 SLURM + Apptainer 환경에서 실행하는 NGS 파이프라인 러너입니다. 이 문서는 정의·목적, 코드 구조, 설정 스키마, 확장 방법을 다룹니다.

---

## 1. 개발 목적

- **목표**: 서비스(TSO500, myeloid, lymphoid 등)마다 스크립트·스케줄러를 따로 두지 않고, **YAML 설정과 샘플 CSV만으로** 동일한 실행 방식으로 NGS 파이프라인을 돌리기 위함.
- **해결하고자 하는 것**:
  - 파이프라인 단계를 코드가 아니라 **설정(DAG)** 으로 관리해, 단계 추가·순서 변경 시 YAML만 수정하면 되도록 함.
  - SLURM + Apptainer를 공통 레이어로 두고, step 단위로 partition·이미지·컨테이너 유무를 지정할 수 있게 함.
  - 샘플별 병렬 실행과 batch( run 단위 1회 실행 )를 **strategy** 하나로 구분해, 의존성(depends_on)과 완료 추적(done 파일)을 일관되게 처리함.
- **대상 사용자**: 파이프라인을 수정·확장하는 개발자, 새 서비스·process·step을 YAML로 추가하는 운영자.

---

## 2. 정의 및 용어

| 용어 | 설명 |
|------|------|
| **eoneflow** | 본 프로젝트. YAML 기반 NGS 파이프라인 러너(실행 엔진). |
| **서비스** | 하나의 NGS 파이프라인 상품/워크플로. 예: TSO500, myeloid. `version.name`과 `service/<이름>/` 디렉터리로 구분됨. |
| **config** | 한 서비스에 대응하는 설정 YAML. `version`, `settings`, `images`, `processes` 등으로 실행 방식과 DAG를 정의함. |
| **process** | 실행 단위의 그룹. 예: `01_tso500`, `02_annotation`. main에서 **순차** 실행되며, 내부에는 여러 step이 있음. |
| **step** | process 안의 단일 작업. SLURM job 하나와 1:1. `depends_on`으로 선행 step 완료 후 실행됨. |
| **run_id** | 한 번의 파이프라인 실행을 구분하는 ID. 보통 입력 CSV 파일명(확장자 제외). run 디렉터리 이름이 됨. |
| **strategy** | process 단위. **batch**: run_id 기준 1건만 실행(샘플 루프 없음). 미지정 시 샘플별로 process 실행. |
| **tags** | CSV의 `tag` 컬럼과 연동. process/step에 `tags: [DNA]` 등이 있으면 해당 tag 샘플만 실행. |
| **done 파일** | step 완료 시 생성되는 플래그 파일. 경로: `run_dir/<process>/<sample_id>/<step>_<sample_id>.done` (batch면 sample_id 자리에 run_id). |

---

## 3. 아키텍처 개요

```
┌─────────────────────────────────────────────────────────────────┐
│  main.py                                                        │
│  · CSV 로드, run_dir 생성, FASTQ rsync                           │
│  · process 순차 실행 (batch면 run_id 1건, 아니면 샘플별 병렬)      │
│  · Kafka 메시징(분석 시작/종료)                                   │
└───────────────────────────┬─────────────────────────────────────┘
                            │ config, run_dir, sample_name, process
                            ▼
┌─────────────────────────────────────────────────────────────────┐
│  pipeline/core.py  (NGSPipeline)                                 │
│  · process 내 step DAG 해석 (depends_on, tags)                    │
│  · step별 SLURM 스크립트 생성 (.sh) → sbatch 제출 → .done 생성    │
│  · batch vs per_sample 의존성 처리 (run_id vs 샘플별 done)        │
└───────────────────────────┬─────────────────────────────────────┘
                            │
        ┌───────────────────┼───────────────────┐
        ▼                   ▼                   ▼
  dag_plot.py         messaging.py        (step command)
  · workflow_dag.png  · analysis_started  · image: apptainer / none
                      · analysis_completed · command 치환: {sample_id}, {run_dir}, {run_id}
```

- **진입점**: `src/main.py` — CLI 인자 파싱, config 로드, process 루프, 샘플별 `NGSPipeline.run_pipeline()` 호출
- **실행 단위**: process → 샘플(또는 batch 시 run_id) → step DAG(비동기, depends_on 순서 보장)
- **완료 추적**: step 완료 시 `run_dir/<process>/<sample_id>/<step>_<sample_id>.done` 생성

---

## 4. 디렉토리 구조

| 경로 | 용도 |
|------|------|
| `src/main.py` | CLI 진입점, CSV/rsync, process 순차 실행, Kafka 훅 |
| `src/pipeline/core.py` | `NGSPipeline`: YAML 해석, SLURM 스크립트 생성·제출, step DAG 실행 |
| `src/pipeline/dag_plot.py` | config 기준 process/step DAG를 PNG로 저장 |
| `src/pipeline/messaging.py` | Kafka 분석 시작/종료 메시지 전송 (settings에 topic/server 있을 때만) |
| `config/*.yaml` | 서비스별 파이프라인 설정 (version, settings, images, processes) |
| `service/<서비스명>/` | csv, run/<run_id>, reference (스크립트·참조 데이터) |
| `docs/CHANGELOG.md` | 버전별 변경 이력 |
| `docs/DEVELOPMENT.md` | 본 개발 문서 |

---

## 5. 설정 YAML 스키마

### 5.1 최상위 키

| 키 | 필수 | 설명 |
|----|------|------|
| `version` | ✓ | `name`(서비스명, run 경로에 사용), `version`, `release_date`, `description`, `creator` 등 |
| `settings` | ✓ | `threads`, `memory`, `partition`, `nodelist`, `scheduler`, `container`, `kafka_topic`, `kafka_server` 등 |
| `images` | ✓ | step에서 참조하는 이미지 이름 → URI 매핑 (예: `bwa: docker://...`) |
| `processes` | ✓ | process 목록 (순서대로 실행) |

### 5.2 process / step

```yaml
processes:
  - name: 01_tso500           # process 식별자
    strategy: batch          # batch: run_id 1건만 실행, 없으면 샘플별 실행
    steps:
      - name: 01a_tso500     # step 식별자 (같은 process 내 고유)
        image: none          # none 이면 컨테이너 없이 노드에서 직접 실행
        partition: dragen    # SLURM partition (step/process에서 설정 가능)
        nodelist: dragen01
        depends_on: []      # 선행 step 또는 "다른process/step" (예: 02_annotation/02f_vep)
        tags: [DNA]          # 선택. CSV tag가 이 목록에 있는 샘플만 이 step 실행
        threads: 33
        command:
          - sh
          - -c
          - " ... {sample_id} {run_dir} {run_id} {threads} ..."
```

- **command 치환**: `{sample_id}`, `{run_dir}`, `{run_id}`, `{threads}`(또는 `{thread}`)가 런타임에 치환됩니다.
- **depends_on**:
  - 같은 process 내 step이면 step 이름만 (예: `02f_vep`) 가능.
  - 다른 process step이면 `process명/step명` (예: `01_tso500/01a_tso500`).
  - **batch process** step 완료는 `run_dir/<process>/<run_id>/<step>_<run_id>.done` 한 개로 추적됩니다.
  - **per-sample process** step 완료는 `run_dir/<process>/<sample_id>/<step>_<sample_id>.done`으로 샘플별 추적됩니다.
  - 배치 process가 샘플별 step에 의존할 때는 `config["_samples"]`에 있는 모든 샘플의 해당 done을 기다립니다.

### 5.3 settings에서 자주 쓰는 항목

| 항목 | 설명 |
|------|------|
| `threads`, `memory` | SLURM 기본값 (step에서 오버라이드 가능) |
| `partition`, `nodelist` | SLURM 기본값 |
| `scheduler` | `slurm` (기본) |
| `container` | `apptainer` 또는 `singularity` |
| `kafka_topic`, `kafka_server` | 설정 시 분석 시작/종료 시 Kafka 전송 (messaging.py) |

---

## 6. 핵심 모듈

### 6.1 main.py

- **역할**: 인자 파싱, config 로드, CSV → 샘플 목록, run_dir 생성, FASTQ rsync, workflow_dag.png 생성, process 순차 실행, Kafka 훅.
- **process 실행**:
  - `strategy == "batch"`: `tasks_for_this_process = [run_id]` (1건)
  - 그 외: `tasks_for_this_process = sample_names` (또는 tags 필터 적용)
  - `ProcessPoolExecutor`로 `run_pipeline_process_for_sample(config, run_dir, force, timestamp, sample_name, process, dry_run)` 병렬 호출.
- **config 주입**: `config["_sample_tags"]`, `config["_samples"]`, `config["execution_timestamp"]`를 설정해 core에서 사용합니다.

### 6.2 pipeline/core.py (NGSPipeline)

- **초기화**: config에서 process/step 매핑(`step_to_process`), `batch_processes` 집합, SLURM/Apptainer 기본값, 이미지 레지스트리, run_dir bind 경로.
- **run_pipeline(sample_name, process, force)**  
  - 해당 process의 steps를 DAG로 해석해 `_run_process_dag_async()` 비동기 실행.
- **step 실행 순서**:  
  - `depends_on`에 따라 같은 process 내 step은 `asyncio.Event`, 다른 process step은 done 파일 대기.  
  - batch 의존은 `run_id` 기준 done, 배치가 샘플별 step에 의존하면 `_samples` 전체 done 대기.
- **스크립트 생성**:  
  - `image: none` → `_create_native_slurm_script()`  
  - 그 외 → `_create_apptainer_slurm_script()` (이미지 URI는 `config["images"][image]`에서 조회).
- **완료 추적**: step 종료 시 `script_path.with_suffix(".done")`에 `done` 내용 기록.

### 6.3 pipeline/dag_plot.py

- **역할**: config의 processes/steps와 depends_on을 읽어 networkx DAG로 만든 뒤 PNG로 저장.
- **호출**: main에서 run_dir에 `workflow_dag.png` 생성 시 사용.

### 6.4 pipeline/messaging.py

- **역할**: `settings.kafka_topic`, `settings.kafka_server`가 있으면 분석 시작/종료 시 Kafka로 메시지 전송.
- **함수**: `send_analysis_started()`, `send_analysis_completed()` (실패 시 실패 샘플·요약 포함).
- **의존성**: `kafka-python` 선택 사항. 없거나 설정이 없으면 전송 생략. kafka 로거는 WARNING으로 올려 연결 INFO 로그를 줄입니다.

---

## 7. 새 서비스 / process / step 추가

### 7.1 새 서비스 추가

1. **config**: `config/<서비스명>.yaml` 생성. `version.name`을 서비스명과 맞춤.
2. **서비스 디렉터리**: `service/<서비스명>/` 아래 `csv/`, `reference/` 등 준비.
3. **실행**: `--config config/<서비스명>.yaml` 로 실행. run 경로는 `service/<version.name>/run/<run_id>/`가 됨.

### 7.2 새 process 추가

- `config/*.yaml`의 `processes`에 항목 추가.
- `name`, `strategy`(선택), `steps` 필수.
- 실행 순서는 YAML에 나열된 순서대로이며, process 간 의존은 `depends_on`에 `다른process/step` 형태로 지정.

### 7.3 새 step 추가

- 해당 process의 `steps`에 step 블록 추가.
- `name`, `command` 필수. `image` 없으면 기본 이미지 사용(또는 `image: none`으로 노드 직접 실행).
- `depends_on`, `tags`, `partition`, `nodelist`, `threads` 등은 필요 시 설정.
- command 문자열에 `{sample_id}`, `{run_dir}`, `{run_id}`, `{threads}` 사용 가능.

---

## 8. 테스트 및 디버깅

- **스크립트만 생성**: `--dry-run` 사용 시 sbatch 제출 없이 `.sh`만 생성.
- **로그**: `service/<서비스명>/run/<run_id>/90.artifacts/<sample_name>/<timestamp>_<sample_name>_all_processes.log`
- **SLURM 출력**: 각 step 스크립트와 같은 디렉터리의 `*.out`, `*.err`
- **재실행**: 해당 process만 `--process`로 지정하고 `--force` 사용.
- **DAG 확인**: run 폴더의 `workflow_dag.png` 또는  
  `PYTHONPATH=src python -m pipeline.dag_plot --config config/TSO500.yaml --output dag.png`

---

## 9. 의존성

- **Python**: 3.x
- **필수**: PyYAML, SLURM, Apptainer(또는 Singularity). step에 `image: none`만 쓰면 컨테이너 없이 실행 가능.
- **선택**: `kafka-python` (Kafka 메시징), `networkx`·`matplotlib` (DAG PNG 생성)

---

## 10. 버저닝

- **버전이 정의되는 곳**: 각 서비스 config YAML의 `version` 블록.
  - `version.version`: 버전 문자열 (예: `26.3.1`). 로그·메시징에서 서비스 라벨과 함께 쓰일 수 있음.
  - `version.release_date`: 배포일 (예: `2026-03-11`).
  - `version.name`: 서비스명. run 경로 `service/<name>/run/...` 에 사용.
- **프로젝트 공통 이력**: [CHANGELOG.md](CHANGELOG.md) 에 Keep a Changelog 형식으로 기록.  
  서비스별 YAML 버전과 CHANGELOG 상단 버전을 맞출지, 서비스는 독립 버전을 가질지는 팀 정책에 따름.
- **릴리스 시 권장 절차**:
  1. 변경 사항을 CHANGELOG의 `[Unreleased]` 또는 새 `[x.y.z] - YYYY-MM-DD` 아래에 Added/Changed/Fixed/Removed로 정리.
  2. 배포하는 서비스 config의 `version.version`, `version.release_date` 를 올림.
  3. (선택) Git 태그 `v26.3.1` 등으로 배포 버전 표시.

---

## 11. 참고

- 사용법·입력 형식·실행 흐름: [README.md](../README.md)
- 버전별 변경: [CHANGELOG.md](CHANGELOG.md)

### 추가로 보완할 수 있는 항목

| 항목 | 설명 |
|------|------|
| **브랜치/커밋 정책** | main 보호, feature 브랜치, 커밋 메시지 규칙(Conventional Commits 등) |
| **테스트** | 단위 테스트(pytest), config 로드·치환 검증, dry-run 스크립트 생성 검증 |
| **CI** | PR 시 린트/테스트 자동 실행(GitHub Actions 등) |
| **환경 변수** | 설정 오버라이드용 env(예: `EONEFLOW_CONFIG`, `KAFKA_SERVER`) 정리 |
| **배포/설치** | 의존성 고정(requirements.txt), 설치 경로·PYTHONPATH 문서화 |
| **트러블슈팅** | 자주 나는 오류와 해결(예: SLURM 타임아웃, 컨테이너 권한, Kafka 연결 실패) |
