#!/usr/bin/env python3
"""
Target Gene BED 파일 생성 스크립트

커맨드라인 인자로 유전자 리스트 파일을 받아, 각 유전자의 MANE Select 또는
MANE Clinical Plus transcript ID를 찾고, GTF 파일에서 해당 transcript의 exon과
gene 정보를 추출하여 BED 파일을 생성합니다.

작성자: Auto-generated
"""

import argparse
import gzip
import re
from pathlib import Path
from typing import Dict, List, Set, Tuple, Optional
import logging

# 로깅 설정
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def load_gene_list(gene_list_path: Path) -> Set[str]:
    """
    유전자 리스트 파일을 로드합니다.

    파일 형식:
        - 한 줄에 하나의 gene symbol (예: TP53)
        - 공백 줄 및 '#' 로 시작하는 주석 줄은 무시

    Args:
        gene_list_path: 유전자 리스트 파일 경로

    Returns:
        중복 제거된 유전자 이름 집합
    """
    genes: Set[str] = set()
    with open(gene_list_path, "r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            for i in line.split(","):
                genes.add(i.strip())
    logger.info("Gene list에서 %d개 유전자를 읽었습니다.", len(genes))
    return genes

def load_mane_summary(mane_file_path: Path) -> Dict[str, Dict]:
    """
    MANE summary 파일을 로드하여 유전자별 transcript ID를 매핑합니다.
    
    Args:
        mane_file_path: MANE summary 파일 경로
        
    Returns:
        {gene_symbol: {'transcript_id': str, 'status': str}} 형태의 딕셔너리
    """
    mane_data = {}
    
    with open(mane_file_path, 'r', encoding='utf-8') as f:
        # 헤더 스킵
        header = f.readline()
        
        for line in f:
            if line.startswith('#'):
                continue
                
            fields = line.strip().split('\t')
            if len(fields) < 10:
                continue
            
            # 컬럼: NCBI_GeneID, Ensembl_Gene, HGNC_ID, symbol, name, 
            #       RefSeq_nuc, RefSeq_prot, Ensembl_nuc, Ensembl_prot, 
            #       MANE_status, GRCh38_chr, chr_start, chr_end, chr_strand
            symbol = fields[3]  # symbol 컬럼
            refseq_nuc = fields[5]  # RefSeq_nuc 컬럼 (transcript ID)
            mane_status = fields[9]  # MANE_status 컬럼
            
            # MANE Select 또는 MANE Clinical Plus만 사용
            if mane_status in ['MANE Select', 'MANE Clinical Plus']:
                # 이미 해당 유전자에 대한 항목이 있고, MANE Select가 우선순위가 높다면 스킵
                if symbol in mane_data:
                    # MANE Select가 더 우선순위가 높음
                    if mane_data[symbol]['status'] == 'MANE Select' and mane_status == 'MANE Clinical Plus':
                        continue
                    # 기존 것이 MANE Clinical Plus이고 새로운 것이 MANE Select면 교체
                    elif mane_data[symbol]['status'] == 'MANE Clinical Plus' and mane_status == 'MANE Select':
                        mane_data[symbol] = {
                            'transcript_id': refseq_nuc,
                            'status': mane_status
                        }
                else:
                    mane_data[symbol] = {
                        'transcript_id': refseq_nuc,
                        'status': mane_status
                    }
    
    logger.info(f"MANE 파일에서 {len(mane_data)}개 유전자의 transcript ID를 찾았습니다.")
    return mane_data


def parse_gtf_attributes(attributes_str: str) -> Dict[str, str]:
    """
    GTF 파일의 attributes 컬럼을 파싱합니다.
    
    Args:
        attributes_str: GTF attributes 문자열
        
    Returns:
        attributes 딕셔너리
    """
    attributes = {}
    # "key" "value"; 형식으로 파싱
    pattern = r'(\w+)\s+"([^"]+)"'
    matches = re.findall(pattern, attributes_str)
    for key, value in matches:
        attributes[key] = value
    return attributes


def extract_exon_and_gene_from_gtf(
    gtf_file_path: Path,
    transcript_ids: Set[str],
    gene_names: Set[str]
) -> List[Tuple[str, int, int, str, str, str, str, str]]:
    """
    GTF 파일에서 지정된 transcript ID와 gene의 exon 및 gene 정보를 추출합니다.
    
    Args:
        gtf_file_path: GTF 파일 경로 (gzip 압축)
        transcript_ids: 찾을 transcript ID 집합
        gene_names: 찾을 gene 이름 집합
        
    Returns:
        [(chr, start, end, feature_type, gene_name, transcript_id, strand, exon_number), ...] 리스트
        start와 end는 0-based가 아닌 1-based (BED 변환 시 -1 필요)
    """
    results = []
    found_transcripts = set()
    found_genes = set()
    
    logger.info(f"GTF 파일에서 {len(transcript_ids)}개 transcript ID를 검색합니다...")
    
    # GTF 파일 열기 (gzip 압축)
    with gzip.open(gtf_file_path, 'rt', encoding='utf-8') as f:
        for line_num, line in enumerate(f, 1):
            if line.startswith('#'):
                continue
            
            fields = line.strip().split('\t')
            if len(fields) < 9:
                continue
                        
            chr_name = fields[0]            
            feature_type = fields[2]  # gene, transcript, exon 등
            start = int(fields[3])  # 1-based start
            end = int(fields[4])  # 1-based end
            strand = fields[6]
            attributes_str = fields[8]
            
            # attributes 파싱
            attributes = parse_gtf_attributes(attributes_str)
            
            transcript_id = attributes.get('transcript_id', '')
            gene_name = attributes.get('gene_name', '')
            gene_id = attributes.get('gene_id', '')
            exon_number = attributes.get('exon_number', '')
            
            # transcript_id 정리 (공백 제거)
            transcript_id_clean = transcript_id.strip()
            
            # 일반 염색체만 포함 (특수 염색체 제외: 언더스코어나 특수 문자가 포함된 것 제외)
            # 일반 염색체: 1-22, X, Y, MT 또는 chr1-chr22, chrX, chrY, chrM 등
            chr_name_clean = chr_name.replace('chr', '').replace('Chr', '').replace('CHR', '')
            # 특수 염색체 필터링: 언더스코어, 하이픈 등이 포함된 것 제외
            if '_' in chr_name or '-' in chr_name or (chr_name_clean not in [str(i) for i in range(1, 23)] + ['X', 'Y', 'MT', 'M']):
                continue
            
            # transcript_id로 매칭 (NM_ 형태, 버전 번호까지 정확히 매칭)
            # _2, _3 같은 접미사가 붙은 것도 매칭 (예: NM_181552.4_2)
            transcript_id_base = transcript_id_clean.split('_')[0] + '_' + transcript_id_clean.split('_')[1] if '_' in transcript_id_clean else transcript_id_clean
            transcript_id_base = transcript_id_base.split('.')[0] + '.' + transcript_id_base.split('.')[1] if '.' in transcript_id_base else transcript_id_base
            
            # 정확히 일치하거나 접미사가 붙은 형태인지 확인
            matched_transcript_id = None
            for target_id in transcript_ids:
                target_base = target_id.split('_')[0] + '_' + target_id.split('_')[1] if '_' in target_id else target_id
                target_base = target_base.split('.')[0] + '.' + target_base.split('.')[1] if '.' in target_base else target_base
                if transcript_id_base == target_base:
                    matched_transcript_id = target_id
                    break
            
            if matched_transcript_id:
                found_transcripts.add(matched_transcript_id)
                results.append((
                    chr_name,
                    start,
                    end,
                    feature_type,
                    gene_name or gene_id,
                    matched_transcript_id,  # 원본 MANE transcript ID 사용
                    strand,
                    exon_number,
                    attributes_str
                ))
            # gene_name으로도 매칭 (transcript 정보가 없는 경우, gene feature만)
            elif gene_name in gene_names and feature_type == 'gene':
                found_genes.add(gene_name)
                results.append((
                    chr_name,
                    start,
                    end,
                    feature_type,
                    gene_name,
                    '',
                    strand,
                    '',
                    attributes_str
                ))
    
    logger.info(f"GTF에서 {len(found_transcripts)}개 transcript와 {len(found_genes)}개 gene을 찾았습니다.")
    logger.info(f"총 {len(results)}개의 feature를 추출했습니다.")
    
    return results

def create_gtf_file(
    output_path: Path,
    gtf_results: List[Tuple[str, int, int, str, str, str, str, str]],
) -> None:
    """
    GTF 파일을 생성합니다.
    """
    with gzip.open(output_path, 'wt', encoding='utf-8') as f:
        sorted_results = sorted(gtf_results, key=lambda x: (x[0], x[1]))

        for chr_name, start, end, feature_type, gene_name, transcript_id, strand, exon_number, attributes_str in sorted_results:
            f.write(f"{chr_name}\t.\t{feature_type}\t{start}\t{end}\t.\t{strand}\t.\t{attributes_str}\n")
    
    logger.info(f"GTF 파일을 생성했습니다: {output_path}")

def create_bed_file(
    output_path: Path,
    gtf_results: List[Tuple[str, int, int, str, str, str, str, str]],
) -> None:
    """
    GTF 결과를 BED 파일 형식으로 저장합니다.
    
    BED 형식: chr, start (0-based), end (1-based), name, score, strand
    추가 정보: gene_name, transcript_id, feature_type, exon_number
    
    Args:
        output_path: 출력 BED 파일 경로
        gtf_results: GTF 추출 결과 리스트
        mane_data: MANE 데이터 (gene_name -> transcript_id 매핑)
    """
    # BED 파일 작성
    with open(output_path, 'w', encoding='utf-8') as f:
        # BED 헤더 (선택사항)
        f.write("#chr\tstart\tend\tname\tscore\tstrand\tgene_name\ttranscript_id\tfeature_type\texon_number\n")
        
        # 결과 정렬 (chr, start 순서)
        sorted_results = sorted(gtf_results, key=lambda x: (x[0], x[1]))
        
        for chr_name, start, end, feature_type, gene_name, transcript_id, strand, exon_number, attributes_str in sorted_results:
            if feature_type != "CDS": continue
            # BED 형식: chr, start (0-based), end (1-based), name, score, strand
            # GTF는 1-based이므로 start를 0-based로 변환 (start - 1)
            bed_start = start - 1
            bed_end = end
            
            # chromosome 이름에서 "chr" 접두사 제거 (NCBI 버전)
            chr_name_clean = chr_name.replace('chr', '').replace('Chr', '').replace('CHR', '')
            
            # name 필드: gene_name 또는 transcript_id
            name = gene_name if gene_name else transcript_id
            
            # score는 '.' 사용
            score = '.'
            
            # BED 파일 작성 (tab 구분)
            f.write(f"{chr_name_clean}\t{bed_start}\t{bed_end}\t{name}\t{score}\t{strand}\t{gene_name}\t{transcript_id}\t{feature_type}\t{exon_number}\n")
    
    logger.info(f"BED 파일을 생성했습니다: {output_path}")


def parse_args() -> argparse.Namespace:
    """
    커맨드라인 인자를 파싱합니다.

    - 유전자 리스트 파일을 입력받아 대상 유전자들을 결정합니다.
    - MANE 파일, GTF 파일, 출력 BED 경로는 기본값을 두고 필요시 인자로 변경할 수 있습니다.

    Returns:
        파싱된 인자 네임스페이스
    """
    parser = argparse.ArgumentParser(
        description="Target Gene BED 파일 생성 (유전자 리스트 파일 기반)"
    )
    parser.add_argument(
        "--gene-list",
        type=str,
        required=True,
        help="유전자 심볼 리스트 파일 경로 (한 줄에 하나의 gene symbol)",
    )
    parser.add_argument(
        "--mane-file",
        type=str,
        required=True,
        help="MANE summary 파일 경로 (예: MANE.GRCh38.v1.5.summary.txt)",
    )
    parser.add_argument(
        "--gtf-file",
        type=str,
        required=True,
        help="RefSeq GTF 파일 경로 (예: hg19.ncbiRefSeq.gtf.gz)",
    )
    parser.add_argument(
        "--output-bed",
        type=str,
        required=True,
        help="생성할 BED 파일 경로",
    )
    parser.add_argument(
        "--output-gtf",
        type=str,
        required=True,
        help="생성할 GTF 파일 경로",
    )
    return parser.parse_args()


def main():
    """
    메인 함수
    """
    args = parse_args()

    gene_list_path = Path(args.gene_list)
    mane_file_path = Path(args.mane_file)
    gtf_file_path = Path(args.gtf_file)
    output_bed_path = Path(args.output_bed)
    output_gtf_path = Path(args.output_gtf)

    # 1. Target genes 읽기 (유전자 리스트 파일에서)
    logger.info("Target genes를 유전자 리스트 파일에서 읽어옵니다...")
    target_genes = load_gene_list(gene_list_path)
    
    # 2. MANE 파일에서 transcript ID 찾기
    logger.info("MANE 파일에서 transcript ID를 찾습니다...")
    mane_data = load_mane_summary(mane_file_path)
    
    # 3. Target genes에 해당하는 transcript ID 수집
    transcript_ids = set()
    found_genes = set()
    missing_genes = []
    
    for gene in target_genes:
        if gene in mane_data:
            transcript_id = mane_data[gene]['transcript_id']
            transcript_ids.add(transcript_id)
            found_genes.add(gene)
            logger.debug(f"{gene}: {transcript_id} ({mane_data[gene]['status']})")
        else:
            missing_genes.append(gene)
            logger.warning(f"{gene}: MANE 파일에서 transcript ID를 찾을 수 없습니다.")
    
    logger.info(f"MANE에서 {len(found_genes)}개 유전자의 transcript ID를 찾았습니다.")
    if missing_genes:
        logger.warning(f"MANE에서 찾을 수 없는 유전자: {', '.join(missing_genes)}")
    
    # 4. GTF 파일에서 exon과 gene 정보 추출
    logger.info("GTF 파일에서 exon과 gene 정보를 추출합니다...")
    gtf_results = extract_exon_and_gene_from_gtf(
        gtf_file_path,
        transcript_ids,
        target_genes
    )
    
    if not gtf_results:
        logger.error("GTF 파일에서 정보를 찾을 수 없습니다.")
        return
    
    # 5. BED 파일 생성
    logger.info("BED 파일을 생성합니다...")
    create_bed_file(output_bed_path, gtf_results)
    
    # 5. GTF 파일 생성
    logger.info("GTF 파일을 생성합니다...")
    create_gtf_file(output_gtf_path, gtf_results)

    logger.info("작업이 완료되었습니다.")


if __name__ == '__main__':
    main()
