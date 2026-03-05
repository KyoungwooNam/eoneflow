#!/usr/bin/env python3
"""
BED 파일에서 "chr" 접두사 제거 스크립트
"""

import argparse
import logging
from pathlib import Path

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def remove_chr_from_bed(input_bed: Path, output_bed: Path = None, force: bool = False):
    """
    BED 파일의 첫 번째 컬럼(염색체 이름)에서 "chr" 접두사 제거
    
    Args:
        input_bed: 입력 BED 파일 경로
        output_bed: 출력 BED 파일 경로 (기본값: input_bed의 _nochr 버전)
        force: 기존 파일이 있어도 덮어쓰기 여부
    """
    if not input_bed.exists():
        raise FileNotFoundError(f"Input BED file not found: {input_bed}")
    
    # 출력 파일 경로 설정
    if output_bed is None:
        # 입력 파일명에 _nochr 추가
        output_bed = input_bed.parent / f"{input_bed.stem}_nochr{input_bed.suffix}"
    
    # 출력 파일 존재 확인
    if output_bed.exists() and not force:
        logger.warning(f"Output file already exists: {output_bed}. Use --force to overwrite.")
        return
    
    logger.info(f"Processing BED file: {input_bed}")
    logger.info(f"Output file: {output_bed}")
    
    processed_lines = 0
    with open(input_bed, 'r') as infile, open(output_bed, 'w') as outfile:
        for line in infile:
            line = line.rstrip('\n\r')
            if not line or line.startswith('#'):
                # 빈 줄이나 주석 줄은 그대로 출력
                outfile.write(line + '\n')
                continue
            
            # 탭으로 분리
            fields = line.split('\t')
            if not fields:
                outfile.write(line + '\n')
                continue
            
            # 첫 번째 컬럼(염색체 이름)에서 "chr" 제거
            chrom = fields[0]
            if chrom.startswith('chr'):
                fields[0] = chrom[3:]  # "chr" 제거
            elif chrom.startswith('Chr'):
                fields[0] = chrom[3:]  # "Chr" 제거
            elif chrom.startswith('CHR'):
                fields[0] = chrom[3:]  # "CHR" 제거
            
            # 처리된 줄 쓰기
            outfile.write('\t'.join(fields) + '\n')
            processed_lines += 1
    
    logger.info(f"Processed {processed_lines} lines")
    logger.info(f"Output saved to: {output_bed}")


def process_directory(bed_dir: Path, force: bool = False):
    """
    디렉토리 내의 모든 BED 파일 처리
    
    Args:
        bed_dir: BED 파일들이 있는 디렉토리
        force: 기존 파일이 있어도 덮어쓰기 여부
    """
    if not bed_dir.exists():
        raise FileNotFoundError(f"Directory not found: {bed_dir}")
    
    bed_files = list(bed_dir.glob("*.bed"))
    if not bed_files:
        logger.warning(f"No BED files found in {bed_dir}")
        return
    
    logger.info(f"Found {len(bed_files)} BED files in {bed_dir}")
    
    for bed_file in bed_files:
        # 이미 _nochr가 포함된 파일은 건너뛰기
        if '_nochr' in bed_file.stem:
            logger.info(f"Skipping already processed file: {bed_file}")
            continue
        
        try:
            remove_chr_from_bed(bed_file, force=force)
        except Exception as e:
            logger.error(f"Error processing {bed_file}: {e}")
            continue


def main():
    parser = argparse.ArgumentParser(
        description='Remove "chr" prefix from chromosome names in BED files',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
사용 예시:
  # 단일 파일 처리
  python3 src/remove_chr_from_bed.py --input reference/edsf/file.bed
  
  # 디렉토리 내 모든 BED 파일 처리
  python3 src/remove_chr_from_bed.py --dir reference/edsf
  
  # 출력 파일명 지정
  python3 src/remove_chr_from_bed.py --input file.bed --output file_nochr.bed
        """
    )
    parser.add_argument(
        '--input',
        type=str,
        default=None,
        help='Input BED file path'
    )
    parser.add_argument(
        '--output',
        type=str,
        default=None,
        help='Output BED file path (기본값: input 파일명에 _nochr 추가)'
    )
    parser.add_argument(
        '--dir',
        type=str,
        default=None,
        help='Process all BED files in directory'
    )
    parser.add_argument(
        '--force',
        action='store_true',
        help='Overwrite existing output files'
    )
    
    args = parser.parse_args()
    
    if args.dir:
        # 디렉토리 처리 모드
        bed_dir = Path(args.dir)
        if not bed_dir.is_absolute():
            bed_dir = Path.cwd() / bed_dir
        process_directory(bed_dir, force=args.force)
    elif args.input:
        # 단일 파일 처리 모드
        input_bed = Path(args.input)
        if not input_bed.is_absolute():
            input_bed = Path.cwd() / input_bed
        
        output_bed = None
        if args.output:
            output_bed = Path(args.output)
            if not output_bed.is_absolute():
                output_bed = Path.cwd() / output_bed
        
        remove_chr_from_bed(input_bed, output_bed, force=args.force)
    else:
        parser.print_help()
        parser.error("Either --input or --dir must be specified")


if __name__ == '__main__':
    main()
