# eoneflow

YAML 기반 NGS 파이프라인 러너. 설정과 샘플 CSV만 바꾸면 lymphoid, myeloid, TSO500 등 어떤 서비스에서든 동일한 실행 방식으로 돌립니다.

- **실행 환경**: Apptainer(Singularity) 컨테이너 + SLURM
- **설정**: 서비스별 YAML에 process/step DAG 정의
- **입력**: CSV 샘플 목록 → run 디렉토리에 FASTQ 복사 후 process별 샘플 병렬 실행

---

## 요구 사항

- Python 3.x
- SLURM
- Apptainer (또는 Singularity)
- 각 서비스용 참조 데이터 (`service/<서비스명>/reference/`)

---

## 디렉토리 구조

```
eoneflow/
├── src/
│   ├── main.py              # 진입점
│   ├── pipeline/            # YAML 해석, SLURM/Apptainer 스크립트 생성·제출
│   └── utils/
├── yaml/                    # 서비스별 파이프라인 설정
│   ├── lymphoid.yaml
│   ├── lymphoidv2.yaml
│   ├── myeloid.yaml
│   └── TSO500.yaml
├── service/                 # 서비스별 csv, run, reference (git 제외)
├── containers/              # 도구별 컨테이너 문서
├── reference/               # 공용 참조 데이터
├── script/                  # 사전/사후 처리 스크립트
└── sif/                     # Apptainer 이미지 캐시 (git 제외)
```

- **run 경로**: `service/<서비스명>/run/<run_id>/`  
  `run_id`는 입력 CSV 파일명(확장자 제외)입니다.

---

## 사용법

### 기본 실행

```bash
# 전체 process 실행
python3 src/main.py \
  --config yaml/lymphoid.yaml \
  --input-csv service/lymphoid/csv/260120_NDX551234_RUO_0078_AH53M7AFXC.csv \
  --process all

# 특정 process만 실행 (쉼표 구분)
python3 src/main.py \
  --config yaml/lymphoid.yaml \
  --input-csv service/lymphoid/csv/260120_NDX551234_RUO_0078_AH53M7AFXC.csv \
  --process 01_preprocess,03_qc

# 완료된 스텝도 재실행
python3 src/main.py \
  --config yaml/lymphoid.yaml \
  --input-csv service/lymphoid/csv/260120_NDX551234_RUO_0078_AH53M7AFXC.csv \
  --process all \
  --force
```

### 인자

| 인자 | 설명 |
|------|------|
| `--config` | 설정 YAML 경로 (필수) |
| `--input-csv` | 샘플 CSV 경로 (필수). 컬럼: `sample_id`, `fastq_r1`, `fastq_r2`, `tag` |
| `--process` | 실행할 process 이름. `all` 또는 쉼표 구분 (예: `01_preprocess,03_qc`) |
| `--force` | 이미 완료된 스텝도 재실행 |

---

## 입력

### CSV 형식

| 컬럼 | 설명 |
|------|------|
| `sample_id` | 샘플 ID (고유) |
| `fastq_r1` | R1 FASTQ 절대 경로 |
| `fastq_r2` | R2 FASTQ 절대 경로 |
| `tag` | 선택 (빈 값 가능) |

실행 시 CSV에 적힌 FASTQ가 `service/<서비스명>/run/<run_id>/99.fastq/`로 rsync 복사됩니다.  
파일명은 `{sample_id}_1.fastq.gz`, `{sample_id}_2.fastq.gz` 형태로 저장됩니다.

---

## 실행 흐름

1. CSV 로드 → run 디렉토리 생성 → `99.fastq/`로 FASTQ 복사
2. YAML의 `processes` 순서대로 process 실행
3. 각 process는 샘플 단위로 병렬 실행 (ProcessPoolExecutor)
4. 샘플별로 YAML의 step DAG에 따라 `depends_on` 순서대로 SLURM job 제출·완료 대기
5. 로그: `run_dir/90.artifacts/<sample_name>/<timestamp>_<sample_name>_all_processes.log`

---

## 서비스별 설정

- **YAML**: `yaml/<서비스명>.yaml` 에서 `version.name`이 서비스명이 됩니다.
- **참조 데이터**: `service/<서비스명>/reference/` 가 컨테이너 내부 `/work/reference` 로 마운트됩니다.
- **CSV**: `service/<서비스명>/csv/` 에 두거나, `--input-csv`로 경로만 맞추면 됩니다.

파이프라인 단계별 상세는 `src/README.md`를 참고하세요.

---

## 문제 해결

- **로그**: `service/<서비스명>/run/<run_id>/90.artifacts/<sample_name>/*.log`
- **SLURM 출력**: 각 step 스크립트와 같은 디렉토리의 `*.out`, `*.err`
- **재실행**: 해당 process만 `--process`로 지정하고 `--force` 사용

---

## 라이선스 / 저작자

프로젝트 정책에 따릅니다.
