# Strelka Containerfile

Strelka (Small variant caller) 이미지를 빌드하기 위한 Containerfile입니다.

## 사전 요구사항

- Podman이 설치되어 있어야 합니다.
- 빌드 시 인터넷 연결이 필요합니다 (GitHub에서 Strelka 소스 코드를 clone합니다).

## 빌드 방법

### 방법 1: build.sh 스크립트 사용 (권장)

가장 간단한 방법은 제공된 빌드 스크립트를 사용하는 것입니다:

```bash
# 태그 목록을 보여주고 선택받음
./containers/strelka/build.sh

# 특정 버전으로 빌드
./containers/strelka/build.sh --version v2.9.10

# 특정 이미지 이름/태그로 빌드
./containers/strelka/build.sh --version v2.9.10 --tag nkw0228/strelka:v2.9.10

# 빌드만 하고 push는 하지 않음
./containers/strelka/build.sh --version v2.9.10 --no-push
```

**옵션:**
- `--version <version>`: Strelka Git 태그 버전 지정 (기본값: 태그 목록에서 선택)
- `--tag <tag>`: 이미지 태그 지정 (기본값: nkw0228/strelka:<version>)
- `--no-push`: 빌드만 하고 push는 하지 않음

**기본 동작:**
- 버전 미지정 시: 태그 목록을 표시하고 사용자 선택을 받음
- 기본 이미지 이름: `nkw0228/strelka`
- 빌드 후 자동으로 `nkw0228/strelka:<version>` 태그로 push

### 방법 2: Podman 직접 사용

프로젝트 루트 디렉토리에서 다음 명령어를 실행하세요:

```bash
# 특정 버전으로 빌드
podman build \
    --build-arg STRELKA_VERSION=v2.9.10 \
    -f containers/strelka/Containerfile \
    -t nkw0228/strelka:v2.9.10 \
    .

# 빌드 후 push
podman push nkw0228/strelka:v2.9.10
```

## 사용 방법

빌드된 이미지를 사용하려면:

```bash
# nkw0228에서 pull하여 사용
podman pull nkw0228/strelka:v2.9.10
podman run --rm nkw0228/strelka:v2.9.10 configureStrelkaGermlineWorkflow.py --version

# Strelka 실행 예시 (Germline)
podman run --rm -v /path/to/data:/data nkw0228/strelka:v2.9.10 \
  configureStrelkaGermlineWorkflow.py \
  --bam /data/sample.bam \
  --referenceFasta /data/reference.fa \
  --runDir /data/strelka_output

# Strelka 실행 예시 (Somatic)
podman run --rm -v /path/to/data:/data nkw0228/strelka:v2.9.10 \
  configureStrelkaSomaticWorkflow.py \
  --normalBam /data/normal.bam \
  --tumorBam /data/tumor.bam \
  --referenceFasta /data/reference.fa \
  --runDir /data/strelka_output
```

## 참고

- Strelka 소스 코드는 GitHub에서 직접 clone합니다: `https://github.com/Illumina/strelka.git`
- Strelka는 C++ 프로젝트이며 CMake를 사용하여 빌드합니다.
- Strelka는 `/opt/strelka/bin/`에 설치됩니다.
- 태그 형식은 v로 시작합니다 (예: v2.9.10, v2.9.9, v2.9.8).
- Strelka는 Manta와 함께 사용하면 더 나은 indel 성능을 제공합니다.
