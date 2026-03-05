# fastp Containerfile

fastp (ultra-fast all-in-one FASTQ preprocessor) 이미지를 빌드하기 위한 Containerfile입니다.

## 사전 요구사항

- Podman이 설치되어 있어야 합니다.
- 빌드 시 인터넷 연결이 필요합니다 (GitHub에서 fastp 소스 코드를 clone합니다).

## 빌드 방법

### 방법 1: build.sh 스크립트 사용 (권장)

가장 간단한 방법은 제공된 빌드 스크립트를 사용하는 것입니다:

```bash
# 기본 버전 (v1.1.0)으로 빌드하고 nkw0228에 push
./containers/fastp/build.sh

# 특정 버전으로 빌드
./containers/fastp/build.sh --version v1.1.0

# 특정 이미지 이름/태그로 빌드
./containers/fastp/build.sh --version v1.1.0 --tag nkw0228/fastp:v1.1.0

# 빌드만 하고 push는 하지 않음
./containers/fastp/build.sh --version v1.1.0 --no-push
```

**옵션:**
- `--version <version>`: fastp Git 태그 버전 지정 (기본값: v1.1.0)
- `--tag <tag>`: 이미지 태그 지정 (기본값: nkw0228/fastp:<version>)
- `--no-push`: 빌드만 하고 push는 하지 않음

**기본 동작:**
- 기본 버전: `v1.1.0`
- 기본 이미지 이름: `nkw0228/fastp`
- 빌드 후 자동으로 `nkw0228/fastp:<version>`와 `nkw0228/fastp:latest` 태그로 push

### 방법 2: Podman 직접 사용

프로젝트 루트 디렉토리에서 다음 명령어를 실행하세요:

```bash
# 기본 버전 (v1.1.0)으로 빌드
podman build \
    --build-arg FASTP_VERSION=v1.1.0 \
    -f containers/fastp/Containerfile \
    -t nkw0228/fastp:v1.1.0 \
    .

# 빌드 후 push
podman push nkw0228/fastp:v1.1.0
podman push nkw0228/fastp:latest
```

## 사용 방법

빌드된 이미지를 사용하려면:

```bash
# nkw0228에서 pull하여 사용
podman pull nkw0228/fastp:v1.1.0
podman run --rm nkw0228/fastp:v1.1.0 fastp --help

# 또는 최신 버전 사용
podman pull nkw0228/fastp:latest
podman run --rm nkw0228/fastp:latest fastp --help

# fastp 실행 예시
podman run --rm -v /path/to/data:/data nkw0228/fastp:v1.1.0 \
  fastp -i /data/input1.fq -I /data/input2.fq \
        -o /data/output1.fq -O /data/output2.fq \
        -j /data/report.json -h /data/report.html
```

## 참고

- fastp 소스 코드는 GitHub에서 직접 clone합니다: `https://github.com/OpenGene/fastp.git`
- 기본적으로 `v1.1.0` 태그를 사용하여 빌드합니다.
- 빌드된 이미지는 자동으로 `nkw0228/fastp`에 push됩니다.
- fastp는 `/opt/fastp/bin/fastp`에 설치됩니다.
- fastp는 isa-l과 libdeflate 라이브러리가 필요합니다.
