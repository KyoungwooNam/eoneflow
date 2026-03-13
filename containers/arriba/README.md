# Arriba Containerfile

Arriba (Fast and accurate gene fusion detection from RNA-Seq data) 이미지를 빌드하기 위한 Containerfile입니다.

- **저장소:** [suhrig/arriba](https://github.com/suhrig/arriba)
- STAR 기반의 RNA-Seq gene fusion 검출 도구이며, DREAM SMC-RNA Challenge에서 우승한 도구입니다.

## 사전 요구사항

- Podman이 설치되어 있어야 합니다.
- 빌드 시 인터넷 연결이 필요합니다 (GitHub Releases에서 Arriba tarball을 다운로드합니다).
- **참고:** Arriba는 git clone이 아닌 [릴리스 tarball](https://github.com/suhrig/arriba/releases) 사용을 권장합니다 (blacklist 등 DB 파일 포함).

## 빌드 방법

### 방법 1: build.sh 스크립트 사용 (권장)

```bash
# 태그 목록을 보여주고 선택받음
./containers/arriba/build.sh

# 특정 버전으로 빌드
./containers/arriba/build.sh --version v2.5.1

# 특정 이미지 이름/태그로 빌드
./containers/arriba/build.sh --version v2.5.1 --tag nkw0228/arriba:v2.5.1

# 빌드만 하고 push는 하지 않음
./containers/arriba/build.sh --version v2.5.1 --no-push
```

**옵션:**
- `--version <version>`: Arriba 릴리스 태그 버전 지정 (기본값: 태그 목록에서 선택)
- `--tag <tag>`: 이미지 태그 지정 (기본값: nkw0228/arriba:<version>)
- `--no-push`: 빌드만 하고 push는 하지 않음

**기본 동작:**
- 버전 미지정 시: 태그 목록을 표시하고 사용자 선택을 받음
- 기본 이미지 이름: `nkw0228/arriba`
- 빌드 후 자동으로 `nkw0228/arriba:<version>` 태그로 push

### 방법 2: Podman 직접 사용

프로젝트 루트 디렉토리에서:

```bash
podman build \
    --build-arg ARRIBA_VERSION=v2.5.1 \
    -f containers/arriba/Containerfile \
    -t nkw0228/arriba:v2.5.1 \
    .

podman push nkw0228/arriba:v2.5.1
```

## 사용 방법

빌드된 이미지에는 다음 래퍼 스크립트가 포함됩니다.

- **download_references.sh**: 참조/데이터베이스 다운로드 (예: `GRCh37+gtf`, `GRCh38+gtf`)
- **arriba.sh**: RNA-Seq FASTQ로 fusion 검출 파이프라인 실행
- **draw_fusions.sh**: fusion 결과 시각화 (R 기반)

```bash
# 참조 다운로드 (볼륨 마운트 필요)
podman run --rm -v /path/to/references:/references nkw0228/arriba:v2.5.1 download_references.sh GRCh37+gtf

# Fusion 검출 (read1/read2, references, output 볼륨 마운트)
podman run --rm \
  -v /path/to/refs:/references \
  -v /path/to/fastq:/reads \
  -v /path/to/output:/output \
  -e THREADS=8 \
  nkw0228/arriba:v2.5.1 \
  arriba.sh
```

자세한 사용법은 [Arriba 문서](https://github.com/suhrig/arriba/wiki)를 참고하세요.

## 참고

- Arriba 소스/데이터는 GitHub Releases tarball에서 설치합니다: `https://github.com/suhrig/arriba/releases`
- 태그 형식은 `v`로 시작합니다 (예: v2.5.1, v2.5.0).
- 이미지 기반은 Ubuntu Noble(24.04)이며, STAR(`rna-star`), samtools, R 패키지 등이 포함됩니다.
