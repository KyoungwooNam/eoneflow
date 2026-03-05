# NGS Pipeline for Hematologic Cancer Analysis

Docker 기반 혈액암 분석을 위한 NGS 파이프라인입니다.

## 파이프라인 개요

이 파이프라인은 **tumor-only, paired-end** 모드를 지원하며, SLURM 작업 스케줄러를 통해 병렬로 실행됩니다.

### 주요 특징

- **6단계 파이프라인**: QC & Trimming → Mapping → Dedup → Variant Calling → Annotation → Final Results
- **병렬 처리**: 여러 샘플을 동시에 처리하며, 단계별로 동기화하여 실행
- **자동 샘플 탐지**: `99.fastq` 디렉토리에서 FASTQ 파일을 자동으로 스캔하여 샘플 목록 생성
- **UMI 모드 지원**: UMI 기반 consensus 생성 또는 전통적인 MarkDuplicates 방식 선택 가능
- **SLURM 기반**: 모든 작업을 SLURM을 통해 Docker 컨테이너에서 실행
- **단계별 선택 실행**: 특정 단계만 실행하거나 강제 재실행 가능

## 파이프라인 단계

### 전체 파이프라인 플로우

```mermaid
graph TD
    A[Raw FASTQ<br/>99.fastq/] --> B[Step 1: QC & Trimming<br/>fastp]
    B --> C[Step 2: Mapping<br/>FASTQ→Unmapped BAM + BWA-MEM]
    C --> D{Step 3: Dedup}
    D -->|UMI Mode| E1[3a: MergeBamAlignment]
    E1 --> E2[3b: Group Reads by UMI]
    E2 --> E3[3c: Call Molecular Consensus]
    E3 --> E4[3d: Consensus Alignment]
    E4 --> E5[3e: Filter Consensus Reads]
    E5 --> E6[Final Consensus BAM]
    D -->|Non-UMI Mode| F1[3a: MarkDuplicates]
    F1 --> F2[Marked Duplicates BAM]
    E6 --> G[Step 3f: BAM Stats<br/>GATK CollectHsMetrics]
    F2 --> G
    E6 --> H[Step 3g: DepthOfCoverage<br/>for ART-DeCo]
    F2 --> H
    E6 --> I[Step 3h: VerifyBamID<br/>Freemix Calculation]
    F2 --> I
    G --> J[Step 3i: ART-DeCo<br/>Cross-sample Contamination]
    H --> J
    I --> J
    E6 --> K[Step 4: Variant Calling]
    F2 --> K
    K --> L1[4a: Mutect2]
    K --> L2[4b: VarScan2]
    K --> L3[4c: Strelka2]
    K --> L4[4d: Pindel]
    K --> L5[4e: CNVkit]
    K --> L6[4f: FLT3-ITD]
    L1 --> M[Step 4f: Merge Variants<br/>mutect2, varscan2, strelka2]
    L2 --> M
    L3 --> M
    M --> N[Step 4g: Add AD/DP Info]
    N --> O[Step 5: Annotation<br/>병렬 실행]
    O --> P1[5a: VEP]
    O --> P2[5b: Nirvana]
    O --> P3[5c: SpliceAI]
    O --> P4[5d: Pindel VEP]
    P1 --> Q[Step 6: Final Results<br/>Excel Report]
    P2 --> Q
    P3 --> Q
    P4 --> Q
    L4 --> P4
    L6 --> Q
```

### Step 1: Quality Control and Trimming (fastp)

**목적**: Raw FastQ 파일의 품질 검사 및 어댑터 제거, 품질 필터링

**입력**:
- `{run-dir}/99.fastq/{sample}_1.fastq`
- `{run-dir}/99.fastq/{sample}_2.fastq`

**출력**:
- `{run-dir}/01.qc_trimmed/{sample}_trimmed_1.fastq.gz`
- `{run-dir}/01.qc_trimmed/{sample}_trimmed_2.fastq.gz`
- `{run-dir}/01.qc_trimmed/{sample}_fastp.json`
- `{run-dir}/01.qc_trimmed/{sample}_fastp.html`

**도구**: fastp
- 어댑터 자동 탐지 (`--detect_adapter_for_pe`)
- 최소 리드 길이 및 품질 필터링
- JSON 및 HTML 리포트 생성

### Step 2: Mapping

**목적**: FastQ 파일을 참조 게놈에 정렬

**서브스텝**:
- **Step 2a**: FastQ → Unmapped BAM 변환 (fgbio FastqToBam)
  - UMI 정보 보존을 위한 BAM 형식 변환
- **Step 2b**: BWA-MEM Alignment
  - Trimming된 FastQ를 직접 사용하여 정렬
  - Paired-end 리드 정렬

**입력**:
- `01.qc_trimmed/{sample}_trimmed_1.fastq.gz`
- `01.qc_trimmed/{sample}_trimmed_2.fastq.gz`

**출력**:
- `02.mapping/unmapped_bam/{sample}_unmapped.bam`
- `02.mapping/aligned/{sample}_aligned.bam`

### Step 3: Deduplication

**목적**: 중복 리드 제거 (UMI 모드 또는 MarkDuplicates)

#### UMI Mode (`--umi` 플래그 사용)

**서브스텝**:
- **Step 3a**: MergeBamAlignment
  - Unmapped BAM과 Aligned BAM 병합
  - 원본 정보(UMI 등)를 유지하면서 alignment 정보 추가
- **Step 3b**: Group Reads by UMI (fgbio)
  - UMI를 기반으로 리드 그룹화
- **Step 3c**: Call Molecular Consensus (fgbio)
  - UMI 그룹에서 분자 합의 서열 생성
- **Step 3d**: Consensus Alignment (BWA-MEM)
  - 합의 서열을 참조 게놈에 재정렬
- **Step 3e**: Filter Consensus Reads (fgbio)
  - 품질 기준에 맞는 합의 리드만 유지
- **Step 3f**: Calculate BAM Statistics (GATK CollectHsMetrics)
  - Hybrid-selection 메트릭 계산
- **Step 3g**: Calculate DepthOfCoverage (GATK DepthOfCoverage)
  - ART-DeCo 입력 파일 생성
- **Step 3h**: Calculate Freemix with VerifyBamID
  - 샘플 오염도 측정

**출력**:
- `03.dedup/merged/{sample}_merged.bam`
- `03.dedup/umi_grouped/{sample}_umi_grouped.bam`
- `03.dedup/consensus/{sample}_consensus.bam`
- `03.dedup/consensus_aligned/{sample}_consensus_aligned.bam`
- `03.dedup/final_consensus/{sample}_final_consensus.bam` ⭐
- `03.dedup/final_consensus/{sample}.hs_metrics.txt`
- `03.dedup/final_consensus/{sample}_depthofcoverage.cov`
- `03.dedup/verifybamid/{sample}_verifybamid.selfSM`

#### Non-UMI Mode (기본값)

**서브스텝**:
- **Step 3a**: MarkDuplicates (GATK)
  - 전통적인 중복 마킹 방식
- **Step 3f**: Calculate BAM Statistics (GATK CollectHsMetrics)
- **Step 3g**: Calculate DepthOfCoverage (GATK DepthOfCoverage)
- **Step 3h**: Calculate Freemix with VerifyBamID

**출력**:
- `03.dedup/marked_duplicates/{sample}_marked_duplicates.bam` ⭐
- `03.dedup/marked_duplicates/{sample}.hs_metrics.txt`
- `03.dedup/marked_duplicates/{sample}_depthofcoverage.cov`
- `03.dedup/verifybamid/{sample}_verifybamid.selfSM`

#### Step 3i: ART-DeCo (Cross-sample Contamination Detection)

**실행 시점**: Step 3 완료 후 (모든 샘플의 Step 3f, 3g 완료 대기 후)

**목적**: 샘플 간 교차 오염도 측정

**입력**: 모든 샘플의 `*_depthofcoverage.cov` 파일

**출력**:
- `03.dedup/art_deco/CoveragePath.txt`
- `03.dedup/art_deco/art_deco_ART-DeCo_Long_Report.tsv`
- `03.dedup/art_deco/art_deco_ART-DeCo.tsv`

**특징**: 한 번만 실행되며 모든 샘플의 depthofcoverage.cov 파일을 자동으로 수집

### Step 4: Variant Calling

**목적**: 다양한 변이 호출 도구를 병렬로 실행

**서브스텝** (병렬 실행):
- **Step 4a**: Mutect2 (GATK)
  - 체세포 변이 탐지
  - gnomAD 리소스 사용
- **Step 4b**: VarScan2
  - samtools mpileup 기반
- **Step 4c**: Strelka2
  - Manta + Strelka2 파이프라인
- **Step 4d**: Pindel
  - Structural variant 호출
- **Step 4e**: CNVkit
  - Copy Number Variation 호출
- **Step 4f**: FLT3-ITD
  - FLT3-ITD 특이 검출
- **Step 4g**: Merge Variants
  - mutect2, varscan2, strelka2 결과 병합
  - VCF 정규화 및 샘플 이름 통일
- **Step 4h**: Parse VCF and Add AD/DP
  - 병합된 VCF에 원본 VCF에서 AD/DP 정보 추가

**활성화된 caller**: `config.yaml`의 `pipeline.enabled_variant_callers` 설정에 따라 결정

**출력**:
- `04.variants/mutect2/{sample}_mutect2.vcf`
- `04.variants/varscan2/{sample}_varscan2.vcf`
- `04.variants/strelka2/{sample}_strelka2.vcf.gz`
- `04.variants/pindel/{sample}_pindel.vcf`
- `04.variants/cnvkit/{sample}_cnvkit.vcf`
- `04.variants/flt3_itd/{sample}/`
- `04.variants/merge/{sample}_merged.vcf.gz`
- `04.variants/merge/{sample}_merged_with_depth.vcf.gz` ⭐

### Step 5: Annotation

**목적**: 변이에 기능적 주석 추가

**서브스텝** (병렬 실행):
- **Step 5a**: VEP Annotation
  - Ensembl Variant Effect Predictor
  - 변이의 기능적 영향, 유전자 정보, population frequency 등
- **Step 5b**: Nirvana Annotation
  - Illumina Nirvana 주석 도구
  - ClinVar, COSMIC 등 데이터베이스 정보
- **Step 5c**: SpliceAI Filtering
  - SpliceAI를 사용한 splicing 영향 변이 필터링
- **Step 5d**: Pindel VEP Annotation
  - Pindel 변이에 대한 별도 VEP 주석

**입력**:
- `04.variants/merge/{sample}_merged_with_depth.vcf.gz`
- `04.variants/pindel/{sample}_pindel.vcf`

**출력**:
- `05.annotated/vep/{sample}_vep.vcf.gz`
- `05.annotated/nirvana/{sample}_nirvana.json.gz`
- `05.annotated/spliceai/{sample}_spliceai_combined.vcf`
- `05.annotated/pindel_vep/{sample}_pindel_vep.vcf.gz`

### Step 6: Final Results Gathering

**목적**: 모든 주석 데이터를 통합하여 최종 Excel 보고서 생성

**입력**:
- VEP VCF 파일
- Nirvana JSON 파일
- SpliceAI VCF 파일
- Pindel VEP VCF 파일
- FLT3-ITD 결과
- fastp JSON (QC 통계)
- VerifyBamID .selfSM (FREEMIX 값)
- ART-DeCo Long Report (% homozygous variants compatible with contamination)

**출력**:
- `06.final/{sample}_final_report.xlsx`
- `06.final/{sample}_final_report.json`
- `06.final/{sample}_summary.txt`

**Excel 시트 구성**:
- **Small_Variant_Total**: VEP + Nirvana 통합 데이터
- **FLT3_ITD**: Pindel + FLT3-ITD 데이터
- **QC**: 품질 통계 (fastp, VerifyBamID, ART-DeCo, BAM stats 등)

## 사용 방법

### 기본 사용법

```bash
# 단일 샘플 처리
python3 src/main.py \
  --config src/config.yaml \
  --run-dir data/test_run \
  --sample SRR33123123

# 모든 샘플 자동 탐지 및 병렬 처리
python3 src/main.py \
  --config src/config.yaml \
  --run-dir data/test_run

# 특정 단계만 실행
python3 src/main.py \
  --config src/config.yaml \
  --run-dir data/test_run \
  --step 4

# 여러 단계 실행
python3 src/main.py \
  --config src/config.yaml \
  --run-dir data/test_run \
  --step 4 5 6

# UMI 모드 활성화
python3 src/main.py \
  --config src/config.yaml \
  --run-dir data/test_run \
  --umi

# 강제 재실행 (출력 파일이 있어도 재생성)
python3 src/main.py \
  --config src/config.yaml \
  --run-dir data/test_run \
  --force

# 병렬 워커 수 지정
python3 src/main.py \
  --config src/config.yaml \
  --run-dir data/test_run \
  --max-workers 4
```

### 명령줄 옵션

| 옵션 | 설명 | 기본값 |
|------|------|--------|
| `--config` | 설정 파일 경로 | `src/config.yaml` |
| `--run-dir` | Run 디렉토리 경로 (필수) | - |
| `--sample` | 특정 샘플 ID (선택적, 없으면 모든 샘플 자동 탐지) | `None` |
| `--step` | 실행할 단계 번호 (1-6, 여러 개 지정 가능) | 모든 단계 (1-6) |
| `--force` | 강제 재실행 (출력 파일이 있어도 재생성) | `False` |
| `--umi` | UMI 모드 활성화 | `False` (MarkDuplicates 사용) |
| `--max-workers` | 병렬 워커 최대 수 | CPU 코어 수 |

### 입력 파일 구조

**FASTQ 파일 위치**:
- `{run-dir}/99.fastq/{sample}_1.fastq` (또는 `_R1.fastq`, `.fastq.gz` 지원)
- `{run-dir}/99.fastq/{sample}_2.fastq` (또는 `_R2.fastq`, `.fastq.gz` 지원)

**지원하는 파일명 패턴**:
- `{sample}_1.fastq` / `{sample}_2.fastq`
- `{sample}_1.fastq.gz` / `{sample}_2.fastq.gz`
- `{sample}_R1.fastq` / `{sample}_R2.fastq`
- `{sample}_R1.fastq.gz` / `{sample}_R2.fastq.gz`

### 출력 디렉토리 구조

```
{run-dir}/
├── 99.fastq/                    # 입력 FASTQ 파일
├── 01.qc_trimmed/               # Step 1: QC 및 Trimming 결과
├── 02.mapping/                  # Step 2: Mapping 결과
│   ├── unmapped_bam/
│   └── aligned/
├── 03.dedup/                    # Step 3: Deduplication 결과
│   ├── merged/                  # (UMI 모드) MergeBamAlignment
│   ├── umi_grouped/             # (UMI 모드) UMI 그룹화
│   ├── consensus/               # (UMI 모드) Consensus 생성
│   ├── consensus_aligned/       # (UMI 모드) Consensus 정렬
│   ├── final_consensus/         # (UMI 모드) 최종 Consensus BAM ⭐
│   ├── marked_duplicates/       # (Non-UMI 모드) MarkDuplicates BAM ⭐
│   ├── verifybamid/             # Step 3h: VerifyBamID 결과
│   └── art_deco/                # Step 3i: ART-DeCo 결과
├── 04.variants/                 # Step 4: Variant Calling 결과
│   ├── mutect2/
│   ├── varscan2/
│   ├── strelka2/
│   ├── pindel/
│   ├── cnvkit/
│   ├── flt3_itd/
│   └── merge/                   # 병합된 VCF ⭐
├── 05.annotated/                # Step 5: Annotation 결과
│   ├── vep/
│   ├── nirvana/
│   ├── spliceai/
│   └── pindel_vep/
├── 06.final/                    # Step 6: 최종 결과 ⭐
├── logs/                        # 샘플별 로그 파일 (한 파일에 계속 append)
│   ├── {sample}.log
│   └── {job_name}_{timestamp}.out/err  # SLURM 작업별 로그
└── sh/                          # 생성된 SLURM 스크립트
    └── {job_name}_{timestamp}.sh
```

## 병렬 처리 및 동기화

### 단계별 동기화 병렬 처리

파이프라인은 **단계별 동기화 방식**으로 여러 샘플을 병렬 처리합니다:

1. **Step 1**: 모든 샘플의 Step 1이 완료될 때까지 병렬 실행
2. **Step 2**: 모든 샘플의 Step 2가 완료될 때까지 병렬 실행
3. **Step 3**: 모든 샘플의 Step 3가 완료될 때까지 병렬 실행
   - Step 3f, 3g 완료 대기
   - **ART-DeCo 실행** (모든 샘플의 depthofcoverage.cov 수집 후 한 번만 실행)
4. **Step 4**: 모든 샘플의 Step 4가 완료될 때까지 병렬 실행
5. **Step 5**: 모든 샘플의 Step 5가 완료될 때까지 병렬 실행
6. **Step 6**: 모든 샘플의 Step 6가 완료될 때까지 병렬 실행

### 로깅 구조

- **샘플별 로그**: `{run-dir}/logs/{sample}.log`
  - 각 샘플의 모든 단계 로그가 하나의 파일에 계속 append됨
  - 단계 시작 시 구분선 추가
  
- **SLURM 작업별 로그**: `{run-dir}/logs/{job_name}_{timestamp}.out/.err`
  - 각 SLURM 작업의 표준 출력/오류는 별도 파일로 저장
  - 작업별 고유 타임스탬프 포함

### ART-DeCo 자동 실행

Step 3 완료 후, 모든 샘플의 Step 3f (BAM stats) 및 Step 3g (DepthOfCoverage) 작업이 완료될 때까지 대기한 후:
- 자동으로 모든 샘플의 `*_depthofcoverage.cov` 파일을 수집
- `CoveragePath.txt` 파일 생성
- ART-DeCo를 한 번만 실행하여 샘플 간 교차 오염도 측정

## 설정 파일 (config.yaml)

### 주요 설정 항목

**참조 게놈 및 리소스**:
- `reference.genome_fasta`: 참조 게놈 FASTA 파일
- `reference.gnomad_vcf_file`: gnomAD VCF 파일
- `reference.PON_vcf_file`: Panel of Normals VCF 파일
- `reference.target_panel_bed_file`: 타겟 패널 BED 파일
- `reference.art_deco_callable_region_file`: ART-DeCo callable region TSV 파일

**리소스 할당**:
- `resources.threads`: 스레드 수 (기본값: 8)
- `resources.memory_per_cpu`: CPU당 메모리 (기본값: 4G)

**파이프라인 설정**:
- `pipeline.enabled_variant_callers`: 활성화할 variant caller 목록
  - 예: `['mutect2', 'varscan2', 'strelka2', 'pindel', 'cnvkit', 'flt3_itd_ext']`
- `pipeline.merge_callers`: 병합할 caller 목록 (기본값: `['mutect2', 'strelka2', 'varscan2']`)

**도구 설정**:
각 도구는 Docker 이미지 또는 호스트 명령어를 사용할 수 있습니다:
- `tools.*.use_docker`: `true`면 Docker 이미지 사용, `false`면 호스트 명령어 사용
- `tools.*.docker_image`: Docker 이미지 이름

## 혈액암 QC 통계 항목

파이프라인에서 생성되는 QC 통계 항목 및 데이터 소스:

### 1. 성별 (Sex)
- **소스**: BAM 파일의 성별 염색체(X, Y) 커버리지 분석
- **도구**: GATK CollectHsMetrics 또는 samtools stats

### 2. Freemix (%)
- **소스**: VerifyBamID `.selfSM` 파일의 `FREEMIX` 값
- **도구**: VerifyBamID
- **출력 위치**: `03.dedup/verifybamid/{sample}_verifybamid.selfSM`

### 3. Art-Deco (%)
- **소스**: ART-DeCo Long Report TSV 파일의 `% homozygous variants compatible with contamination`
- **도구**: ART-DeCo
- **출력 위치**: `03.dedup/art_deco/art_deco_ART-DeCo_Long_Report.tsv`
- **특징**: 모든 샘플 데이터가 한 파일에 포함되며, 샘플 ID로 해당 값 추출

### 4. Total PF Reads
- **소스**: fastp JSON 리포트 (`summary.after_filtering.total_reads`)
- **출력 위치**: `01.qc_trimmed/{sample}_fastp.json`

### 5-7. Q30 통계 (PCT_Q30_R1, PCT_Q30_R2, PCT_Q30)
- **소스**: fastp JSON 리포트
- **R1**: `summary.after_filtering.read1_q30_rate`
- **R2**: `summary.after_filtering.read2_q30_rate`
- **전체**: `summary.after_filtering.q30_rate`

### 8. MEDIAN_INSERT_SIZE (bp)
- **소스**: GATK CollectHsMetrics 출력
- **출력 위치**: `03.dedup/{marked_duplicates|final_consensus}/{sample}.hs_metrics.txt`

### 9. Duplication Rate (%)
- **소스**: fastp JSON 리포트 (`duplication_rate`)
- **출력 위치**: `01.qc_trimmed/{sample}_fastp.json`

### 10-16. BAM 통계 (MEAN_FAMILY_SIZE, Ontarget Reads, Ontarget %, Unique Molecular Mean Depth, PCT_TARGET_100X, PCT_TARGET_250X, Uniformity)
- **소스**: GATK CollectHsMetrics 출력
- **출력 위치**: `03.dedup/{marked_duplicates|final_consensus}/{sample}.hs_metrics.txt`

## 주의사항

1. **SLURM 환경 필수**: 모든 작업은 SLURM을 통해 실행됩니다
2. **Docker 권한**: Docker 그룹 권한이 필요합니다 (`sg docker` 사용)
3. **파일 시스템**: 네트워크 파일 시스템을 사용하는 경우, 파일 생성 후 즉시 보이지 않을 수 있어 재시도 로직이 포함되어 있습니다
4. **병렬 처리**: 여러 샘플을 병렬 처리할 때는 충분한 리소스와 큐 용량이 필요합니다
5. **ART-DeCo**: Step 3 완료 후 자동 실행되며, 모든 샘플의 DepthOfCoverage 파일이 준비되어야 합니다

## 문제 해결

### 로그 확인

```bash
# 샘플별 로그 확인
tail -f {run-dir}/logs/{sample}.log

# SLURM 작업 로그 확인
ls {run-dir}/logs/{job_name}_*.out
tail -f {run-dir}/logs/{job_name}_{timestamp}.out
```

### 재실행

```bash
# 특정 단계만 재실행
python3 src/main.py --config src/config.yaml --run-dir data/test_run --step 4 --force

# 특정 샘플만 재실행
python3 src/main.py --config src/config.yaml --run-dir data/test_run --sample SRR33123123 --force
```

### ART-DeCo 수동 실행

모든 샘플의 depthofcoverage.cov 파일이 준비된 후:

```python
from pipeline import NGSPipeline

pipeline = NGSPipeline('src/config.yaml', 'data/test_run')
sample_names = ['SRR33123123', 'SRR33123124', ...]  # 모든 샘플 목록
pipeline.run_art_deco(sample_names=sample_names)
```
