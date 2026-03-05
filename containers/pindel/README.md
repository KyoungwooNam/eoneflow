# Pindel Containerfile

Pindel (Structural variant caller) 이미지를 빌드하기 위한 Containerfile입니다.

## 사전 요구사항

- Podman이 설치되어 있어야 합니다.
- 빌드 시 인터넷 연결이 필요합니다 (GitHub에서 Pindel 및 htslib 소스 코드를 clone합니다).

## 빌드 방법

### 방법 1: build.sh 스크립트 사용 (권장)

가장 간단한 방법은 제공된 빌드 스크립트를 사용하는 것입니다:

```bash
# 태그 목록을 보여주고 선택받음
./containers/pindel/build.sh

# 특정 버전으로 빌드
./containers/pindel/build.sh --version v0.2.5b8

# 특정 이미지 이름/태그로 빌드
./containers/pindel/build.sh --version v0.2.5b8 --tag nkw0228/pindel:v0.2.5b8

# 빌드만 하고 push는 하지 않음
./containers/pindel/build.sh --version v0.2.5b8 --no-push
```

**옵션:**
- `--version <version>`: Pindel Git 태그 버전 지정 (기본값: 태그 목록에서 선택)
- `--tag <tag>`: 이미지 태그 지정 (기본값: nkw0228/pindel:<version>)
- `--no-push`: 빌드만 하고 push는 하지 않음

**기본 동작:**
- 버전 미지정 시: 태그 목록을 표시하고 사용자 선택을 받음
- 기본 이미지 이름: `nkw0228/pindel`
- 빌드 후 자동으로 `nkw0228/pindel:<version>` 태그로 push

### 방법 2: Podman 직접 사용

프로젝트 루트 디렉토리에서 다음 명령어를 실행하세요:

```bash
# 특정 버전으로 빌드
podman build \
    --build-arg PINDEL_VERSION=v0.2.5b8 \
    -f containers/pindel/Containerfile \
    -t nkw0228/pindel:v0.2.5b8 \
    .

# 빌드 후 push
podman push nkw0228/pindel:v0.2.5b8
```

## 사용 방법

빌드된 이미지를 사용하려면:

```bash
# nkw0228에서 pull하여 사용
podman pull nkw0228/pindel:v0.2.5b8
podman run --rm nkw0228/pindel:v0.2.5b8 pindel --help

# Pindel 실행 예시
podman run --rm -v /path/to/data:/data nkw0228/pindel:v0.2.5b8 \
  pindel \
  -f /data/reference.fa \
  -i /data/config_file.txt \
  -c ALL \
  -o /data/output_prefix
```

## 참고

- Pindel 소스 코드는 GitHub에서 직접 clone합니다: `https://github.com/genome/pindel.git`
- Pindel은 C++ 프로젝트이며 Makefile과 INSTALL 스크립트를 사용하여 빌드합니다.
- Pindel은 htslib에 의존하므로 컨테이너 빌드 시 htslib도 함께 빌드됩니다.
- Pindel은 `/opt/pindel/bin/`에 설치됩니다.
- 태그 형식은 v로 시작하며 다양한 형식을 지원합니다 (예: v0.2.5b8, v0.2.5, v0.2.4t).
- Pindel은 large deletions, insertions, inversions, tandem duplications 등의 structural variant를 감지합니다.
