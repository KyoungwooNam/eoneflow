#!/bin/bash
#
# VerifyBamID Container Build Script
# 
# VerifyBamID 컨테이너 이미지를 빌드하고 nkw0228에 push하는 스크립트
# 
# 사용 방법:
#   ./containers/verifybamid/build.sh [--version <version>] [--tag <tag_name>] [--no-push]
# 
# 예시:
#   ./containers/verifybamid/build.sh  # 태그 목록을 보여주고 선택받음
#   ./containers/verifybamid/build.sh --version v2.0.1  # 특정 버전 지정
#   ./containers/verifybamid/build.sh --version v2.0.1 --tag nkw0228/verifybamid:v2.0.1
#   ./containers/verifybamid/build.sh --version v2.0.1 --no-push  # push 없이 빌드만
# 
# @author Bioinformatics Team
# @date 2026-01-25

set -e

# 색상 정의
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# 스크립트 위치에서 프로젝트 루트 디렉토리 계산
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONTAINERS_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECT_ROOT="$(cd "$CONTAINERS_DIR/.." && pwd)"
VERIFYBAMID_DIR="${CONTAINERS_DIR}/verifybamid"
CONTAINERFILE="${VERIFYBAMID_DIR}/Containerfile"

# GitHub 저장소 URL
GITHUB_REPO="https://github.com/Griffan/VerifyBamID.git"

# 기본값 설정
VERIFYBAMID_VERSION=""  # 빈 값이면 태그 목록에서 선택
IMAGE_NAME="nkw0228/verifybamid"
PUSH_IMAGE=true

# Containerfile 확인
if [ ! -f "$CONTAINERFILE" ]; then
    echo -e "${RED}ERROR: Containerfile을 찾을 수 없습니다: ${CONTAINERFILE}${NC}"
    exit 1
fi

# 태그 리스트 가져오기 함수 (verifybamid는 v/V로 시작하거나 숫자로 시작: v2.0.1, V2.0.1, 2.0.1 등)
get_tag_list() {
    local repo_url=$1
    # git ls-remote로 태그 목록 가져오기
    # ^{} 같은 annotated tag 참조는 제외
    # v/V로 시작하거나 숫자로 시작하는 버전 태그 필터링
    git ls-remote --tags "$repo_url" | \
        grep -v '\^{}$' | \
        sed 's/.*refs\/tags\///' | \
        grep -E "^[vV]?[0-9]+\.[0-9]+\.[0-9]+$" | \
        sed 's/^[vV]/v/' | \
        sort -V -r | \
        head -20  # 최대 20개만 표시
}

# 파라미터 처리
while [[ $# -gt 0 ]]; do
    case $1 in
        --version)
            VERIFYBAMID_VERSION="$2"
            shift 2
            ;;
        --tag)
            IMAGE_NAME="$2"
            shift 2
            ;;
        --no-push)
            PUSH_IMAGE=false
            shift
            ;;
        *)
            echo -e "${RED}알 수 없는 옵션: $1${NC}"
            echo "사용 방법: $0 [--version <version>] [--tag <tag_name>] [--no-push]"
            exit 1
            ;;
    esac
done

# 버전이 지정되지 않았으면 태그 리스트를 보여주고 선택받기
if [ -z "$VERIFYBAMID_VERSION" ]; then
    echo -e "${YELLOW}사용 가능한 태그를 가져오는 중...${NC}"
    TAG_LIST=$(get_tag_list "$GITHUB_REPO")
    
    if [ -z "$TAG_LIST" ]; then
        echo -e "${RED}ERROR: 태그를 찾을 수 없습니다. --version 옵션으로 버전을 지정해주세요.${NC}"
        exit 1
    fi
    
    echo ""
    echo -e "${BLUE}========================================${NC}"
    echo -e "${BLUE}사용 가능한 VerifyBamID 태그 목록${NC}"
    echo -e "${BLUE}========================================${NC}"
    echo "$TAG_LIST" | nl -w2 -s'. '
    echo ""
    echo -e "${YELLOW}빌드할 버전을 선택하세요 (번호 또는 태그 이름 입력):${NC}"
    read -r USER_INPUT
    
    # 입력값 검증
    if [ -z "$USER_INPUT" ]; then
        echo -e "${RED}ERROR: 버전이 입력되지 않았습니다.${NC}"
        exit 1
    fi
    
    # 입력값이 숫자만 있는지 확인 (번호로 선택한 경우)
    if [[ "$USER_INPUT" =~ ^[0-9]+$ ]]; then
        # 번호로 태그 선택
        VERIFYBAMID_VERSION=$(echo "$TAG_LIST" | sed -n "${USER_INPUT}p")
        if [ -z "$VERIFYBAMID_VERSION" ]; then
            echo -e "${RED}ERROR: 잘못된 번호입니다. 1-$(echo "$TAG_LIST" | wc -l) 사이의 번호를 입력해주세요.${NC}"
            exit 1
        fi
        echo -e "${GREEN}번호 ${USER_INPUT} 선택: ${VERIFYBAMID_VERSION}${NC}"
    else
        # 태그 이름으로 직접 입력한 경우
        VERIFYBAMID_VERSION="$USER_INPUT"
        # 입력한 태그가 리스트에 있는지 확인
        if ! echo "$TAG_LIST" | grep -q "^${VERIFYBAMID_VERSION}$"; then
            echo -e "${RED}ERROR: 입력한 태그 '${VERIFYBAMID_VERSION}'가 목록에 없습니다.${NC}"
            echo -e "${YELLOW}사용 가능한 태그 목록:${NC}"
            echo "$TAG_LIST" | nl -w2 -s'. '
            exit 1
        fi
        echo -e "${GREEN}선택한 버전: ${VERIFYBAMID_VERSION}${NC}"
    fi
    echo ""
fi

# 이미지 태그 생성 (버전 포함)
TAG="${IMAGE_NAME}:${VERIFYBAMID_VERSION}"

# 빌드 시작
echo -e "${BLUE}========================================${NC}"
echo -e "${BLUE}VerifyBamID 컨테이너 이미지 빌드${NC}"
echo -e "${BLUE}========================================${NC}"
echo -e "${YELLOW}프로젝트 루트: ${PROJECT_ROOT}${NC}"
echo -e "${YELLOW}Containerfile: ${CONTAINERFILE}${NC}"
echo -e "${YELLOW}VerifyBamID 버전: ${VERIFYBAMID_VERSION}${NC}"
echo -e "${YELLOW}VerifyBamID 소스: GitHub에서 clone (https://github.com/Griffan/VerifyBamID.git)${NC}"
echo -e "${YELLOW}이미지 태그: ${TAG}${NC}"
if [ "$PUSH_IMAGE" = true ]; then
    echo -e "${YELLOW}Push 대상: ${IMAGE_NAME}${NC}"
fi
echo ""

# Podman 빌드 실행
echo -e "${YELLOW}빌드 시작...${NC}"
cd "$PROJECT_ROOT"

if podman build \
    --build-arg VERIFYBAMID_VERSION="${VERIFYBAMID_VERSION}" \
    -f "$CONTAINERFILE" \
    -t "$TAG" \
    .; then
    echo ""
    echo -e "${GREEN}========================================${NC}"
    echo -e "${GREEN}빌드 완료!${NC}"
    echo -e "${GREEN}========================================${NC}"
    echo -e "${GREEN}이미지 태그: ${TAG}${NC}"
    echo ""
    
    # 이미지 push
    if [ "$PUSH_IMAGE" = true ]; then
        echo -e "${YELLOW}이미지 push 시작...${NC}"
        if podman push "$TAG"; then
            echo -e "${GREEN}이미지 push 완료: ${TAG}${NC}"
        else
            echo -e "${RED}이미지 push 실패: ${TAG}${NC}"
            exit 1
        fi
        
        echo ""
        echo -e "${GREEN}========================================${NC}"
        echo -e "${GREEN}모든 작업 완료!${NC}"
        echo -e "${GREEN}========================================${NC}"
    else
        echo -e "${YELLOW}Push는 건너뜁니다 (--no-push 옵션)${NC}"
    fi
    
    echo ""
    echo -e "${BLUE}사용 예시:${NC}"
    echo -e "  podman run --rm ${TAG} VerifyBamID"
    exit 0
else
    echo ""
    echo -e "${RED}========================================${NC}"
    echo -e "${RED}빌드 실패!${NC}"
    echo -e "${RED}========================================${NC}"
    exit 1
fi
