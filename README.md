# eoneflow

YAML 기반 NGS 파이프라인 러너. 설정과 샘플 CSV만 바꾸면 lymphoid, myeloid, TSO500 등 어떤 서비스에서든 동일한 실행 방식으로 돌립니다.

- **실행 환경**: Apptainer(Singularity) 컨테이너 + SLURM (또는 `image: none` 시 노드 로컬 실행)
- **설정**: 서비스별 YAML에 process/step DAG 정의
- **입력**: CSV 샘플 목록 → run 디렉토리에 FASTQ 복사 후 process별 샘플 병렬 실행

---

## 요구 사항

- Python 3.x
- SLURM
- Apptainer (또는 Singularity). 단, YAML에서 `image: none`인 step은 컨테이너 없이 노드에서 직접 실행
- 각 서비스용 참조 데이터: `service/<서비스명>/reference/`
- DAG 시각화(선택): `networkx`, `matplotlib` → run 폴더에 `workflow_dag.png` 자동 생성

---

## 디렉토리 구조

```
eoneflow/
├── src/
│   ├── main.py              # 진입점
│   └── pipeline/            # YAML 해석, SLURM/Apptainer 스크립트 생성·제출
│       ├── core.py          # DAG 실행, dry_run 지원
│       └── dag_plot.py      # DAG 이미지 생성
├── config/                  # 서비스별 파이프라인 설정 YAML
│   ├── lymphoid.yaml
│   ├── lymphoidv2.yaml
│   ├── myeloid.yaml
│   ├── TSO500.yaml
│   └── example.yaml
├── service/                 # 서비스별 csv, run, reference
│   └── <서비스명>/
│       ├── csv/
│       ├── run/<run_id>/    # 실행 결과, 99.fastq, workflow_dag.png 등
│       └── reference/
├── containers/              # 도구별 컨테이너 문서
├── docs/
│   └── CHANGELOG.md         # 버전별 변경 이력
└── sif/                     # Apptainer 이미지 캐시 (git 제외)
```

- **run 경로**: `service/<서비스명>/run/<run_id>/`  
  `run_id`는 입력 CSV 파일명(확장자 제외)입니다.
- **workflow_dag.png**: 실행 시 run 폴더에 자동 생성 (process/step DAG 시각화).
- **버전/변경 이력**: [docs/CHANGELOG.md](docs/CHANGELOG.md)
- **개발 문서**: [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) (아키텍처, 설정 스키마, 확장 방법)

---

## 사용법

### 기본 실행

```bash
# 전체 process 실행
python3 src/main.py \
  --config config/myeloid.yaml \
  --input-csv service/myeloid/csv/260120_NDX551234_RUO_0078_AH53M7AFXC.csv \
  --process all

# 특정 process만 실행 (쉼표 구분)
python3 src/main.py \
  --config config/myeloid.yaml \
  --input-csv service/myeloid/csv/260120_NDX551234_RUO_0078_AH53M7AFXC.csv \
  --process 01_preprocess,03_qc

# 완료된 스텝도 재실행
python3 src/main.py \
  --config config/myeloid.yaml \
  --input-csv service/myeloid/csv/260120_NDX551234_RUO_0078_AH53M7AFXC.csv \
  --process all \
  --force

# 스크립트만 생성 (sbatch 제출 없음)
python3 src/main.py \
  --config config/TSO500.yaml \
  --input-csv service/tso500/csv/260303_ADX00161_0015_AHJ5JNDRX7.csv \
  --process all \
  --dry-run
```

### 인자

| 인자 | 설명 |
|------|------|
| `--config` | 설정 YAML 경로 (필수) |
| `--input-csv` | 샘플 CSV 경로 (필수). 컬럼: `sample_id`, `fastq_r1`, `fastq_r2`, `tag` |
| `--process` | 실행할 process 이름. `all` 또는 쉼표 구분 (예: `01_preprocess,03_qc`) |
| `--force` | 이미 완료된 스텝도 재실행 |
| `--dry-run` | SLURM 스크립트만 생성하고 sbatch 제출하지 않음 |

---

## 입력

### CSV 형식

| 컬럼 | 설명 |
|------|------|
| `sample_id` | 샘플 ID (고유) |
| `fastq_r1` | R1 FASTQ 절대 경로 (비어 있으면 해당 샘플은 rsync 건너뜀) |
| `fastq_r2` | R2 FASTQ 절대 경로 (비어 있으면 해당 샘플은 rsync 건너뜀) |
| `tag` | 선택. process/step의 `tags` 필터와 연동 (예: DNA, RNA) |

실행 시 CSV에 경로가 있는 FASTQ만 `service/<서비스명>/run/<run_id>/99.fastq/`로 rsync 복사됩니다.  
파일명은 `{sample_id}_1.fastq.gz`, `{sample_id}_2.fastq.gz` 형태로 저장됩니다.

### YAML에서 태그 필터 (tags)

- **process**에 `tags: [DNA]` 처럼 지정하면, 해당 process는 CSV의 `tag`가 그 목록에 있는 샘플만 실행합니다.
- **step**에 `tags: [DNA]`를 지정하면, 그 step만 해당 tag 샘플에 대해 실행되고 나머지 샘플은 스킵됩니다.
- `tags`가 없거나 `none`/빈 리스트이면 모든 샘플에 대해 실행합니다.

---

## 실행 흐름

1. CSV 로드 → run 디렉토리 생성 → `99.fastq/`로 FASTQ rsync (경로 있는 샘플만)
2. run 폴더에 `workflow_dag.png` 생성 (config 기준 DAG 시각화)
3. YAML의 `processes` 순서대로 process 실행 (process/step의 `tags` 적용 시 해당 샘플만)
4. 각 process는 샘플(또는 batch 시 run_id) 단위로 병렬 실행 (ProcessPoolExecutor)
5. 샘플별로 YAML의 step DAG에 따라 `depends_on` 순서대로 SLURM job 제출·완료 대기
6. 로그: `run_dir/90.artifacts/<sample_name>/<timestamp>_<sample_name>_all_processes.log`

---

## 기타 기능

- **FASTQ MD5**: `src/main.py`의 `compute_fastq_md5sum(run_dir)`로 `99.fastq/md5sum.txt` 생성, `verify_fastq_md5sum(run_dir)`로 검증 가능.
- **DAG 이미지 단독 생성**: `PYTHONPATH=src python -m pipeline.dag_plot --config config/myeloid.yaml --output pipeline_dag.png`

---

## 서비스별 설정

- **YAML**: `config/<서비스명>.yaml` 등. `version.name`이 서비스명이 되며, run 경로는 `service/<version.name>/run/...`입니다.
- **참조 데이터**: `service/<서비스명>/reference/` 가 컨테이너 내부에서 참조 경로로 마운트됩니다.
- **CSV**: `service/<서비스명>/csv/` 에 두거나, `--input-csv`로 경로만 맞추면 됩니다.

파이프라인 단계별 상세는 `src/README.md`를 참고하세요.

---

## 문제 해결

- **로그**: `service/<서비스명>/run/<run_id>/90.artifacts/<sample_name>/*.log`
- **SLURM 출력**: 각 step 스크립트와 같은 디렉터리의 `*.out`, `*.err`
- **재실행**: 해당 process만 `--process`로 지정하고 `--force` 사용
- **스크립트만 확인**: `--dry-run`으로 생성된 `.sh`만 확인 후 필요 시 수동 sbatch

---

## 라이선스 / 저작자

프로젝트 정책에 따릅니다.
