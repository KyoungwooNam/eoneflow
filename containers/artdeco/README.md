# ART-DeCo Containerfile

ART-DeCo (Detection and characterization of cross-contamination) 이미지를 빌드하기 위한 Containerfile입니다.

## 사전 요구사항

- Podman이 설치되어 있어야 합니다.
- 빌드 시 인터넷 연결이 필요합니다 (SourceForge에서 ART-DeCo 소스를 다운로드합니다).

## 빌드 방법

### 방법 1: build.sh 스크립트 사용 (권장)

가장 간단한 방법은 제공된 빌드 스크립트를 사용하는 것입니다:

```bash
# 기본 태그로 빌드 및 push
./containers/artdeco/build.sh

# 특정 이미지 이름/태그로 빌드
./containers/artdeco/build.sh --tag nkw0228/artdeco:custom

# 빌드만 하고 push는 하지 않음
./containers/artdeco/build.sh --no-push
```

**옵션:**
- `--tag <tag>`: 이미지 태그 지정 (기본값: nkw0228/artdeco:latest)
- `--no-push`: 빌드만 하고 push는 하지 않음

**기본 동작:**
- 기본 이미지 이름: `nkw0228/artdeco`
- 기본 태그: `latest`
- 빌드 후 자동으로 push

### 방법 2: Podman 직접 사용

프로젝트 루트 디렉토리에서 다음 명령어를 실행하세요:

```bash
# 빌드
podman build \
    -f containers/artdeco/Containerfile \
    -t nkw0228/artdeco:latest \
    .

# 빌드 후 push
podman push nkw0228/artdeco:latest
```

## 사용 방법

빌드된 이미지를 사용하려면:

```bash
# nkw0228에서 pull하여 사용
podman pull nkw0228/artdeco:latest
podman run --rm nkw0228/artdeco:latest perl /opt/artdeco/bin/ART-DeCo.pl -h

# ART-DeCo 실행 예시
podman run --rm -v /path/to/data:/data nkw0228/artdeco:latest \
  perl /opt/artdeco/bin/ART-DeCo.pl \
  -a /data/PolymorphismsInformation.tsv \
  -d /data/ \
  -i /data/CoveragePathExample.txt \
  -o /data/output
```

## 참고

- ART-DeCo 소스 코드는 SourceForge에서 직접 다운로드합니다: `https://sourceforge.net/projects/ngs-art-deco/files/ART-DeCo.tar.gz/download`
- ART-DeCo는 Perl과 R 스크립트로 구성된 도구이며 별도의 빌드 과정이 필요 없습니다.
- ART-DeCo는 `/opt/artdeco/bin/`에 설치됩니다.
- 예제 데이터는 `/opt/artdeco/data/`에 포함되어 있습니다.
- ART-DeCo는 NGS 샘플 간 cross-contamination을 감지하고 특성화하는 도구입니다.
