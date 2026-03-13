# ichorCNA Containerfile

ichorCNA (Estimating tumor fraction in cell-free DNA from ultra-low-pass whole genome sequencing) 이미지를 빌드하기 위한 Containerfile입니다.

- **저장소:** [broadinstitute/ichorCNA](https://github.com/broadinstitute/ichorCNA)
- ULP-WGS(0.1x coverage) cell-free DNA에서 tumor fraction 추정용 HMM 기반 R 도구입니다.

## 사전 요구사항

- Podman이 설치되어 있어야 합니다.
- 빌드 시 인터넷 연결이 필요합니다 (GitHub clone 및 Bioconductor/CRAN 패키지 설치).

## 빌드 방법

### 방법 1: build.sh 스크립트 사용 (권장)

```bash
# 태그 목록을 보여주고 선택받음
./containers/ichorCNA/build.sh

# 특정 버전으로 빌드
./containers/ichorCNA/build.sh --version v0.2.0

# 특정 이미지 이름/태그로 빌드
./containers/ichorCNA/build.sh --version v0.2.0 --tag nkw0228/ichorcna:v0.2.0

# 빌드만 하고 push는 하지 않음
./containers/ichorCNA/build.sh --version v0.2.0 --no-push
```

**옵션:**
- `--version <version>`: ichorCNA Git 태그 버전 지정 (기본값: 태그 목록에서 선택)
- `--tag <tag>`: 이미지 태그 지정 (기본값: nkw0228/ichorcna:<version>)
- `--no-push`: 빌드만 하고 push는 하지 않음

### 방법 2: Podman 직접 사용

프로젝트 루트 디렉토리에서:

```bash
podman build \
    --build-arg ICHORCNA_VERSION=v0.2.0 \
    -f containers/ichorCNA/Containerfile \
    -t nkw0228/ichorcna:v0.2.0 \
    .

podman push nkw0228/ichorcna:v0.2.0
```

## 사용 방법

빌드된 이미지에는 다음이 포함됩니다.

- **runIchorCNA**: 메인 분석 스크립트 래퍼 (`scripts/runIchorCNA.R`)
- **createPanelOfNormals.R**: Panel of normals 생성 (스크립트 경로: `/opt/ichorCNA/scripts/`)

필수 인자: `--WIG`(tumor WIG), `--gcWig`(GC-content WIG). 자세한 옵션은 [ichorCNA Wiki](https://github.com/broadinstitute/ichorCNA/wiki) 참고.

```bash
# 도움말(옵션 목록) 보기
podman run --rm nkw0228/ichorcna:v0.2.0

# 실행 예시 (WIG 파일 등 볼륨 마운트)
podman run --rm \
  -v /path/to/wigs:/data \
  -v /path/to/output:/out \
  nkw0228/ichorcna:v0.2.0 \
  runIchorCNA \
  --WIG /data/tumor.wig \
  --gcWig /data/gc.wig \
  --id sample1 \
  --outDir /out
```

## 참고

- ichorCNA는 R 패키지이며, HMMcopy(Bioconductor), GenomicRanges, GenomeInfoDb, plyr 등에 의존합니다.
- 태그 형식은 `v`로 시작합니다 (예: v0.2.0, v0.1.0).
- 이미지 기반은 Ubuntu 22.04이며, R 4.1.x 및 Bioconductor 패키지가 포함됩니다.
