#!/bin/bash
#
# FLT3_ITD_ext Container Build Script
# 
# FLT3_ITD_ext 컨테이너 이미지를 빌드하고 nkw0228에 push하는 스크립트
# 
# 사용 방법:
#   ./containers/flt3_itd_ext/build.sh [--version <version>] [--tag <tag_name>] [--no-push]
# 
# 예시:
#   ./containers/flt3_itd_ext/build.sh  # 기본 버전(master)으로 빌드
#   ./containers/flt3_itd_ext/build.sh --version master  # 특정 버전 지정
#   ./containers/flt3_itd_ext/build.sh --version master --tag nkw0228/flt3_itd_ext:master
#   ./containers/flt3_itd_ext/build.sh --version master --no-push  # push 없이 빌드만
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
FLT3_ITD_EXT_DIR="${CONTAINERS_DIR}/flt3_itd_ext"
CONTAINERFILE="${FLT3_ITD_EXT_DIR}/Containerfile"

# GitHub 저장소 URL
GITHUB_REPO="https://github.com/ht50/FLT3_ITD_ext.git"

# 기본값 설정
FLT3_ITD_EXT_VERSION="master"  # 기본값: master 브랜치
IMAGE_NAME="nkw0228/flt3_itd_ext"
PUSH_IMAGE=true

# Containerfile 확인
if [ ! -f "$CONTAINERFILE" ]; then
    echo -e "${RED}ERROR: Containerfile을 찾을 수 없습니다: ${CONTAINERFILE}${NC}"
    exit 1
fi

# 파라미터 처리
while [[ $# -gt 0 ]]; do
    case $1 in
        --version)
            FLT3_ITD_EXT_VERSION="$2"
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

# 이미지 태그 생성 (버전 포함)
TAG="${IMAGE_NAME}:${FLT3_ITD_EXT_VERSION}"

# 빌드 시작
echo -e "${BLUE}========================================${NC}"
echo -e "${BLUE}FLT3_ITD_ext 컨테이너 이미지 빌드${NC}"
echo -e "${BLUE}========================================${NC}"
echo -e "${YELLOW}프로젝트 루트: ${PROJECT_ROOT}${NC}"
echo -e "${YELLOW}Containerfile: ${CONTAINERFILE}${NC}"
echo -e "${YELLOW}FLT3_ITD_ext 버전: ${FLT3_ITD_EXT_VERSION}${NC}"
echo -e "${YELLOW}FLT3_ITD_ext 소스: GitHub에서 clone (https://github.com/ht50/FLT3_ITD_ext.git)${NC}"
echo -e "${YELLOW}이미지 태그: ${TAG}${NC}"
if [ "$PUSH_IMAGE" = true ]; then
    echo -e "${YELLOW}Push 대상: ${IMAGE_NAME}${NC}"
fi
echo ""

# Podman 빌드 실행
echo -e "${YELLOW}빌드 시작...${NC}"
cd "$PROJECT_ROOT"

if podman build \
    --build-arg FLT3_ITD_EXT_VERSION="${FLT3_ITD_EXT_VERSION}" \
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
    echo -e "  podman run --rm ${TAG} perl /opt/flt3_itd_ext/bin/FLT3_ITD_ext.pl"
    exit 0
else
    echo ""
    echo -e "${RED}========================================${NC}"
    echo -e "${RED}빌드 실패!${NC}"
    echo -e "${RED}========================================${NC}"
    exit 1
fi
