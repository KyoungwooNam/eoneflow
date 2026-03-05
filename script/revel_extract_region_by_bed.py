#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
REVEL 데이터를 BED 파일 기반으로 필터링하는 스크립트

작성자: TSO500 파이프라인
설명: REVEL 데이터를 다운로드하고 BED 파일의 target 영역에 해당하는 variant만 추출
"""

import gzip
import argparse
import sys
import subprocess
import os
import zipfile
import datetime
import yaml

from pathlib import Path


def download_revel_data(version, output_dir):
    """
    REVEL 데이터를 다운로드하고 압축 해제합니다.
    
    Args:
        output_dir: 다운로드할 디렉토리 경로 (기본값: env/vep/revel/)
        
    Returns:
        압축 해제된 파일 경로 또는 None (실패 시)
    """
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    
    revel_url = f"https://rothsj06.dmz.hpc.mssm.edu/revel-v{version}_all_chromosomes.zip"
    zip_file = Path(output_dir) / f"revel-v{version}_all_chromosomes.zip"
    
    print(f"📥 REVEL 데이터 다운로드 시작...")
    print(f"   URL: {revel_url}")
    print(f"   저장 경로: {zip_file}")
    
    # wget을 사용하여 다운로드
    try:
        result = subprocess.run(
            ['wget', '-O', str(zip_file), revel_url],
            capture_output=True,
            text=True,
            check=True
        )
        print(f"✅ 다운로드 완료: {zip_file}")
        try : 
            with zipfile.ZipFile(zip_file, 'r') as zip_ref:
                zip_ref.extractall(output_dir)
            print(f"✅ 압축 해제 완료: {output_dir}")            
            return True
        except zipfile.BadZipFile:
            print(f"❌ 오류: ZIP 파일이 손상되었거나 유효하지 않습니다.")
            return False
        except Exception as e:
            print(f"❌ 압축 해제 실패: {e}")                    
    except subprocess.CalledProcessError as e:
        print(f"❌ 다운로드 실패: {e}")
        print(f"   stderr: {e.stderr}")
        return False

def open_gzip_file(file_path, mode='rt'):
    """gzip 파일 열기"""
    if str(file_path).endswith('.gz'):
        return gzip.open(file_path, mode)
    else:
        return open(file_path, mode)


def parse_bed_file(bed_file):
    """
    BED 파일을 파싱하여 영역 정보를 딕셔너리로 반환합니다.
    
    Args:
        bed_file: BED 파일 경로 (0-based, start inclusive, end exclusive)
        
    Returns:
        {chromosome: [(start, end), ...]} 형식의 딕셔너리
        start, end는 1-based inclusive로 변환됨 (hg19_pos와 비교하기 위해)
        BED는 0-based이므로 1-based로 변환: start = bed_start + 1, end = bed_end
    """
    target_regions = {}
    
    if not Path(bed_file).exists():
        print(f"⚠️  경고: BED 파일을 찾을 수 없습니다: {bed_file}")
        return target_regions
    
    print(f"📂 BED 파일 로드 중: {bed_file}")
    
    with open(bed_file, 'r') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            
            # BED 파일 헤더 라인 (선택적) 스킵
            if line.startswith('#'):
                continue
            if line.startswith('track'):
                continue
            if line.startswith('browser'):
                continue
            
            fields = line.split('\t')
            if len(fields) < 3:
                continue

            try:
                chrom = fields[0].replace('chr', '')  # chr1 -> 1로 변환
                
                # BED는 0-based (start inclusive, end exclusive) → 1-based (start inclusive, end inclusive) 변환
                bed_start = int(fields[1])  # 0-based inclusive
                bed_end = int(fields[2])    # 0-based exclusive
                
                # 1-based inclusive로 변환 (hg19_pos와 비교하기 위해)
                start = bed_start + 1  # 0-based → 1-based
                end = bed_end          # 0-based exclusive → 1-based inclusive
                
                if chrom not in target_regions:
                    target_regions[chrom] = []
                target_regions[chrom].append((start, end))
            except (ValueError, IndexError) as e:
                print(f"⚠️  경고: 라인 파싱 실패 (건너뜀): {line[:50]}...")
                continue
    
    for chrom in target_regions:
        target_regions[chrom].sort()
    total_base = sum(end - start + 1 for regions in target_regions.values() for start, end in regions)
    total_regions = sum(len(regions) for regions in target_regions.values())
    print(f"✅ BED 파일 로드 완료: {len(target_regions)}개 chromosome, 총 {total_regions}개 영역, 총 {total_base:,} bp")
    
    return target_regions


def is_position_in_target_regions(chrom, pos, target_regions):
    """
    주어진 chromosome과 position이 BED 영역에 포함되는지 확인합니다.
    
    Args:
        chrom: chromosome (예: "1", "X", "chr1")
        pos: position (hg19_pos, 1-based)
        target_regions: parse_bed_file()로 파싱한 영역 딕셔너리 (1-based inclusive)
        
    Returns:
        포함되면 True, 아니면 False
    """        
    # chromosome 이름 정규화 (chr 제거)
    chrom = str(chrom).replace('chr', '').strip()
    
    if chrom not in target_regions:
        return False
    
    try:
        pos_int = int(pos)
    except (ValueError, TypeError):
        return False
    
    # 해당 chromosome의 영역들 확인 (1-based inclusive)
    for start, end in target_regions[chrom]:
        if start <= pos_int <= end:
            return True
    
    return False


def extract_revel_by_bed(bed_file, input_revel_file, output_revel_file):
    """
    REVEL TSV 파일에서 BED 영역에 해당하는 variant만 추출합니다.
    
    Args:
        bed_file: BED 파일 경로
        input_revel_file: 입력 REVEL with transcript IDs 파일 경로 (다운로드된 원본)
        output_revel_file: 출력 REVEL with transcript IDs 파일 경로 (최종 결과물, config.yaml에서 지정)
    """
    input_file = Path(input_revel_file)
    output_file = Path(output_revel_file)
    
    # chr,hg19_pos,grch38_pos,ref,alt,aaref,aaalt,REVEL,Ensembl_transcriptid
    if not input_file.exists():
        print(f"❌ 오류: 입력 REVEL 파일을 찾을 수 없습니다: {input_file}")
        return False
    
    # 출력 디렉토리 생성
    output_file.parent.mkdir(parents=True, exist_ok=True)
    
    # BED 파일 파싱
    target_regions = parse_bed_file(bed_file)
    if not target_regions:
        print("❌ 오류: BED 파일이 비어있거나 로드에 실패했습니다.")
        return False
    
    # 파일 처리
    total_lines = 0
    filtered_lines = 0
    
    print(f"📂 입력 파일: {input_file}")
    print(f"📂 출력 파일: {output_file}")
    print(f"📂 BED 파일: {bed_file}")
    
    current_chrom = None
    with open(input_file, 'rt') as infile, \
         open(output_file, 'wt') as outfile:
        
        # 헤더는 첫번째 줄
        header_line = infile.readline().strip()
        if not header_line:
            print("❌ 오류: 입력 파일이 비어있습니다.")
            return False
        
        header = header_line.split(',')
        
        # 헤더 검증
        expected_cols = ['chr', 'hg19_pos', 'grch38_pos', 'ref', 'alt', 'aaref', 'aaalt', 'REVEL', 'Ensembl_transcriptid']
        if len(header) < len(expected_cols):
            print(f"⚠️  경고: 헤더 컬럼 수가 예상보다 적습니다. {len(header)}개 컬럼 발견")
        
        # chr, hg19_pos 컬럼 인덱스 확인
        try:
            chr_idx = header.index('chr') if 'chr' in header else 0
            pos_idx = header.index('hg19_pos') if 'hg19_pos' in header else 1
        except ValueError:
            print(f"⚠️  경고: 예상된 헤더를 찾을 수 없습니다. 첫 번째, 두 번째 컬럼 사용")
            chr_idx = 0
            pos_idx = 1
        
        print(f"✅ 헤더 확인: chr 컬럼={chr_idx}, hg19_pos 컬럼={pos_idx}")
        outfile.write('#'+','.join(header) + '\n')
        
        # 데이터 라인 처리
        for line in infile:
            total_lines += 1
            
            line = line.strip()
            if not line:
                continue
            
            fields = line.split(',')

            try:
                chrom = fields[0].strip()
                if chrom != current_chrom:
                    current_chrom = chrom
                    # tqdm 없이 한 줄에서 처리상태를 갱신하려면, end='\r'와 flush=True 사용
                    print(f"🕒 처리 중: Chromosome {chrom}", end='\r', flush=True)
                    
                hg19_pos = fields[1].strip()
                
                # target 영역에 포함되는지 확인
                if is_position_in_target_regions(chrom, hg19_pos, target_regions):
                    outfile.write(line + '\n')
                    filtered_lines += 1
                    
            except (IndexError, ValueError) as e:
                print(f"⚠️  경고: 라인 파싱 실패 (건너뜀): {line[:50]}...")
                continue
        
    print(f"\n✅ 완료!")
    print(f"📊 총 라인 수: {total_lines:,}")
    print(f"📊 추출된 라인 수: {filtered_lines:,}")
    if total_lines > 0:
        print(f"📊 필터링 비율: {filtered_lines/total_lines*100:.2f}%")
    print(f"📁 출력 파일: {output_file}")
    
    return True


def load_config(config_path):
    """
    config.yaml 파일을 로드합니다.
    
    Args:
        config_path: config.yaml 파일 경로
        
    Returns:
        config 딕셔너리
    """
    with open(config_path, 'r') as f:
        return yaml.safe_load(f)


def get_project_root(config_path):
    """
    config.yaml 파일 경로를 기반으로 프로젝트 루트 디렉토리를 찾습니다.
    
    Args:
        config_path: config.yaml 파일 경로
        
    Returns:
        프로젝트 루트 디렉토리 Path 객체
    """
    config_file = Path(config_path)
    if config_file.is_absolute():
        # 절대 경로인 경우: src/config.yaml 구조 가정
        if config_file.parent.name == 'src':
            return config_file.parent.parent.resolve()
        else:
            return config_file.parent.resolve()
    else:
        # 상대 경로인 경우: 현재 작업 디렉토리 기준으로 해석
        config_resolved = Path.cwd() / config_file
        if config_resolved.parent.name == 'src':
            return config_resolved.parent.parent.resolve()
        else:
            return Path.cwd()


def main():
    """메인 함수"""
    parser = argparse.ArgumentParser(
        description="REVEL 데이터를 BED 파일 기반으로 필터링",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
예시:
  # config.yaml에서 경로를 읽어서 사용:
  python revel_extract_region_by_bed.py --config src/config.yaml -v 1.3
  
  # BED 파일과 REVEL 파일 경로를 직접 지정:
  python revel_extract_region_by_bed.py \\
    -v 1.3 \\
    --bed /path/to/target_panel.bed \\
    --revel-file /path/to/revel_with_transcript_ids.csv
    """
    )
    
    parser.add_argument(
        '--config',
        type=str,
        required=False,
        default="src/config.yaml",
        help='config.yaml 파일 경로 (기본값: src/config.yaml)'
    )
    
    parser.add_argument(
        '-v', '--version',
        type=str,
        required=False,
        default="1.3",
        help='REVEL 버전 (기본값: 1.3)'
    )        
    
    parser.add_argument(
        '--bed',
        type=str,
        required=False,
        default=None,
        help='BED 파일 경로 (지정하지 않으면 config.yaml에서 읽음)'
    )
    
    parser.add_argument(
        '--revel-file',
        type=str,
        required=False,
        default=None,
        help='REVEL with transcript IDs 파일 경로 (지정하지 않으면 config.yaml에서 읽음)'
    )
    
    parser.add_argument(
        '--output-dir',
        type=str,
        required=False,
        default=None,
        help='출력 파일 디렉토리 (기본값: config.yaml의 reference.base_dir/revel/)'
    )
    
    args = parser.parse_args()
    
    # config.yaml 로드
    config_path = Path(args.config)
    if not config_path.exists():
        print(f"❌ 오류: config.yaml 파일을 찾을 수 없습니다: {config_path}")
        return 1
    
    config = load_config(config_path)
    project_root = get_project_root(config_path)
    reference_dir = project_root / config['reference']['base_dir']
    
    # BED 파일 경로 결정
    if args.bed:
        bed_file = Path(args.bed)
    else:
        # config.yaml에서 읽기
        bed_file = reference_dir / config['reference']['target_panel_bed_file']
    
    # 최종 출력 파일 경로 결정 (config.yaml에서 지정한 경로)
    if args.revel_file:
        output_revel_file = Path(args.revel_file)
    else:
        # config.yaml에서 읽기 - 이것이 최종 결과물이 됨
        output_revel_file = reference_dir / config['reference']['revel_with_transcript_ids_file']
    
    # 다운로드 디렉토리 결정 (임시로 원본 파일 저장)
    if args.output_dir:
        download_dir = Path(args.output_dir)
    else:
        # config.yaml의 reference.base_dir/revel/ 사용
        download_dir = reference_dir / "revel"
    
    # 다운로드된 원본 파일 경로 (임시)
    downloaded_revel_file = download_dir / "revel_with_transcript_ids"
    
    print(f"📂 프로젝트 루트: {project_root}")
    print(f"📂 Reference 디렉토리: {reference_dir}")
    print(f"📂 BED 파일: {bed_file}")
    print(f"📂 다운로드 디렉토리: {download_dir}")
    print(f"📂 다운로드된 원본 파일: {downloaded_revel_file}")
    print(f"📂 최종 출력 파일: {output_revel_file}")
    
    # 파일 존재 확인
    if not bed_file.exists():
        print(f"❌ 오류: BED 파일을 찾을 수 없습니다: {bed_file}")
        return 1

    
    download_start_time = datetime.datetime.now()

    print(f"🕒 시작 시간: {download_start_time}")
    # REVEL 원본 파일이 이미 존재하면 다운로드 스킵
    if not downloaded_revel_file.exists():
        success = download_revel_data(args.version, download_dir)
        if not success:
            print("❌ 오류: REVEL 데이터 다운로드에 실패했습니다.")
            return 1
        
        download_end_time = datetime.datetime.now()
        print(f"🕒 다운로드 완료 시간: {download_end_time}")
        print(f"🕒 다운로드 소요 시간: {download_end_time - download_start_time}")
    else:
        print(f"✅ REVEL 원본 파일이 이미 존재합니다. 다운로드를 건너뜁니다: {downloaded_revel_file}")
    
    extract_start_time = datetime.datetime.now()
    success = extract_revel_by_bed(bed_file, downloaded_revel_file, output_revel_file)
    if not success:
        print("❌ 오류: REVEL 데이터 추출에 실패했습니다.")
        return 1    
    extract_end_time = datetime.datetime.now()
    print(f"🕒 추출 완료 시간: {extract_end_time}")
    print(f"🕒 추출 소요 시간: {extract_end_time - extract_start_time}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
