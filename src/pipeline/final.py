"""
Final 모듈
최종 결과 수집 및 리포트 생성
"""

import logging
import json
import shutil
import gzip
import subprocess
from pathlib import Path
from typing import Dict, Any, Optional, List, Tuple
from datetime import datetime
from collections import defaultdict

from openpyxl.drawing.image import Image
import pandas as pd
from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.styles import Alignment
import pysam
import matplotlib.pyplot as plt
import os
logger = logging.getLogger(__name__)

def _parse_vep_vcf(vep_vcf_path: Path) -> pd.DataFrame:
    """
    VEP VCF 파일을 파싱하여 DataFrame으로 변환 (VCF 형식)
    VEP는 --vcf 옵션으로 VCF 형식을 출력하므로 pysam으로 읽어야 함
    
    Args:
        vep_vcf_path: VEP annotation 결과 VCF 파일 경로
    
    Returns:
        pd.DataFrame: VEP 변이 정보를 담은 DataFrame (VEP annotation 정보는 INFO/CSQ 필드에서 추출)
    """    
    logger.info(f"Parsing VEP VCF: {vep_vcf_path}")

    
    try:
        # VEP VCF 파일 읽기 (절대 경로로 변환하여 사용)
        vcf = pysam.VariantFile(str(vep_vcf_path), index_filename=None)
        
        # VCF 헤더에서 CSQ 필드 순서 파싱
        csq_header_fields = []
        if 'CSQ' in vcf.header.info:
            csq_info = vcf.header.info['CSQ']
            if hasattr(csq_info, 'description') and csq_info.description:
                # Description에서 필드 목록 추출
                # 형식: "Consequence annotations from Ensembl VEP. Format: Allele|Consequence|IMPACT|SYMBOL|..."
                desc = csq_info.description
                if 'Format:' in desc:
                    format_part = desc.split('Format:')[1].strip()
                    csq_header_fields = [f.strip() for f in format_part.split('|')]
                    logger.info(f"Parsed CSQ header fields ({len(csq_header_fields)} fields) from VCF header")
        
        # VCF 헤더에서 샘플 목록 확인 (안전한 키 확인을 위해)
        vcf_sample_names = list(vcf.header.samples)
        has_mutect2 = 'MUTECT2' in vcf_sample_names
        has_varscan2 = 'VARSCAN2' in vcf_sample_names
        has_strelka2 = 'STRELKA2' in vcf_sample_names
        has_deepsomatic = 'DEEPSOMATIC' in vcf_sample_names
        logger.info(f"VCF samples in header: {vcf_sample_names}")
        
        rows = []
        for record in vcf:            
            row = {}
                
            # 기본 위치 정보
            chrom = record.chrom
            pos = record.pos
            ref = record.ref
            alt = record.alts[0] if record.alts else ''
            
            # chromosome 정규화
            chrom_normalized = str(chrom).replace('chr', '').replace('Chr', '').replace('CHR', '')
            
            row['Chromosome'] = chrom_normalized
            row['Position'] = pos
            row['Ref Allele'] = ref
            row['Alt Allele'] = alt
            
            # vid 생성: chromosome:position:ref:alt
            row['vid'] = f"{chrom_normalized}:{pos}:{ref}:{alt}"
            row['CSQs'] = []
            # VEP에서 필요한 정보만 추출: CSQ의 gnomADg_AF, NMD
            csq_values = []
            if 'CSQ' in record.info:
                csq = record.info['CSQ']
                if isinstance(csq, (list, tuple)):
                    csq_values = list(csq)
                else:
                    csq_values = [str(csq)]
            
                for csq_value in csq_values:
                    csq_parts = csq_value.split('|')                    
                    csq_dict = dict(zip(csq_header_fields, csq_parts))
                    row['CSQs'].append(csq_dict)

            if len(row['CSQs']) > 0:                                                                          
                row['HGVSg'] = row['CSQs'][0].get('HGVSg', '')
                row['gnomADg_AF'] = row['CSQs'][0].get('gnomADg_AF', '')
            else:
                row['HGVSg'] = '-'
                row['gnomADg_AF'] = '-'

            # FORMAT 필드에서 샘플별 데이터 추출
            # 각 caller(MUTECT2, VARSCAN2, STRELKA2)마다 REF, ALT, FREQ를 계산하여 하나의 컬럼으로 추가
            # Caller 컬럼 생성: 어떤 caller에서 호출되었는지 표시
            
            Caller_INFO = []
            if 'TLOD' in record.info:
                Caller_INFO.append(f"TLOD={','.join([str(x) for x in record.info['TLOD']])}")
            if 'MPOS' in record.info:
                Caller_INFO.append(f"MPOS={','.join([str(x) for x in record.info['MPOS']])}")
            if 'MBQ' in record.info:
                Caller_INFO.append(f"MBQ={','.join([str(x) for x in record.info['MBQ']])}")
            row['Caller_INFO'] = ';'.join(Caller_INFO)

            detected_callers = []
            # 기본값으로 초기화
            row['MUTECT2'] = ".,.,."
            row['VARSCAN2'] = ".,.,."
            row['STRELKA2'] = ".,.,."
            row['DEEPSOMATIC'] = ".,.,."
            row['FILTERS_MUTECT2'] = '-'
            row['FILTERS_VARSCAN2'] = '-'
            row['FILTERS_STRELKA2'] = '-'
            row['FILTERS_DEEPSOMATIC'] = '-'
            # VCF 헤더에 있는 샘플만 안전하게 확인 (in 연산자 사용 가능)
            if has_mutect2:
                mutect_call = record.samples['MUTECT2']
                mutect_ad = mutect_call.get('MUTECT_AD', None)
                if mutect_ad is not None:
                    ref = mutect_ad[0]
                    alt = mutect_ad[1]
                    freq = f"{alt / (ref + alt):.4f}"
                    row['MUTECT2'] = f"{ref},{alt},{freq}"
                    detected_callers.append('MUTECT2')
                    row['FILTERS_MUTECT2'] = mutect_call.get('FT', '-')

            if has_varscan2:
                varscan_call = record.samples['VARSCAN2']
                varscan_rd = varscan_call.get('VARSCAN_RD', None)
                varscan_ad = varscan_call.get('VARSCAN_AD', None)
                if varscan_rd is not None and varscan_ad is not None:
                    ref = varscan_rd
                    alt = varscan_ad[0]
                    freq = f"{alt / (ref + alt):.4f}"
                    row['VARSCAN2'] = f"{ref},{alt},{freq}"
                    detected_callers.append('VARSCAN2')
                    row['FILTERS_VARSCAN2'] = varscan_call.get('FT', '-')
            
            if has_strelka2:
                strelka_call = record.samples['STRELKA2']
                strelka_ad = strelka_call.get('STRELKA_AD', None)
                if strelka_ad is not None:
                    ref = strelka_ad[0]
                    alt = strelka_ad[1]
                    freq = f"{alt / (ref + alt):.4f}"
                    row['STRELKA2'] = f"{ref},{alt},{freq}"
                    detected_callers.append('STRELKA2')
                    row['FILTERS_STRELKA2'] = strelka_call.get('FT', '-')
                
            if has_deepsomatic:
                deepsomatic_call = record.samples['DEEPSOMATIC']
                deepsomatic_ad = deepsomatic_call.get('DEEPSOMATIC_AD', None)
                if deepsomatic_ad is not None:
                    ref = deepsomatic_ad[0]
                    alt = deepsomatic_ad[1]
                    freq = f"{alt / (ref + alt):.4f}"
                    row['DEEPSOMATIC'] = f"{ref},{alt},{freq}"
                    detected_callers.append('DEEPSOMATIC')
                    row['FILTERS_DEEPSOMATIC'] = deepsomatic_call.get('FT', '-')
                    
                    
            priority_caller = ['MUTECT2', 'VARSCAN2', 'DEEPSOMATIC']
            for caller in priority_caller:
                if row[caller] != ".,.,.":
                    row['Total Depth'] = int(row[caller].split(',')[0])+int(row[caller].split(',')[1])
                    row['Alt Depth'] = row[caller].split(',')[1]
                    row['Variant Frequency'] = float(row[caller].split(',')[2]) * 100
                    break
                else:
                    row['Total Depth'] = '-'
                    row['Alt Depth'] = '-'
                    row['Variant Frequency'] = '-'

            # Caller 컬럼 설정: 감지된 caller들을 콤마로 구분하여 저장
            row['Caller'] = ','.join(detected_callers)            
            rows.append(row)
        
        vcf.close()
        
        if not rows:
            logger.warning("No variants found in VEP VCF")
            return pd.DataFrame()
        
        vep_df = pd.DataFrame(rows)
        vep_df.set_index('vid', inplace=True)
        
        logger.info(f"Parsed {len(vep_df)} variants from VEP VCF")
        logger.info(f"VEP DataFrame: {vep_df.head()}")
        return vep_df
        
    except Exception as e:
        logger.error(f"Failed to parse VEP VCF: {e}", exc_info=True)
        return pd.DataFrame()


def _load_revel_data(revel_file_path: Path) -> pd.DataFrame:
    """
    REVEL 데이터 파일을 로드하여 DataFrame으로 반환 (TSO500 스타일)
    
    Args:
        revel_file_path: REVEL with transcript IDs CSV 파일 경로
        형식: chr,hg19_pos,grch38_pos,ref,alt,aaref,aaalt,REVEL,Ensembl_transcriptid
    
    Returns:
        pd.DataFrame: REVEL 데이터 (vid를 인덱스로 사용)
    """
    logger.info(f"Loading REVEL data from: {revel_file_path}")
    
    try:
        # CSV 파일 읽기 (헤더가 없을 수 있음)
        revel_df = pd.read_csv(revel_file_path, sep=',', comment='#', header=None, low_memory=False)
        
        # 컬럼명 설정
        revel_df.columns = ['chr', 'hg19_pos', 'grch38_pos', 'ref', 'alt', 'aaref', 'aaalt', 'REVEL', 'Ensembl_transcriptid']
        
        # vid 생성 (NCBI 방식: chr 제거하여 다른 데이터와 통일)
        # chr 컬럼에서 'chr' 접두사 제거
        revel_df['chr_normalized'] = revel_df['chr'].astype(str).str.replace('chr', '', case=False, regex=False)
        revel_df['vid'] = revel_df['chr_normalized'] + ':' + revel_df['hg19_pos'].astype(str) + ':' + revel_df['ref'].astype(str) + ':' + revel_df['alt'].astype(str)        
        revel_df.drop('chr_normalized', axis=1, inplace=True)  # 임시 컬럼 제거
        
        # vid를 인덱스로 설정
        revel_df.set_index('vid', inplace=True)
        logger.info(f"Loaded {len(revel_df):,} REVEL entries")
        return revel_df
        
    except Exception as e:
        logger.error(f"Failed to load REVEL file: {e}", exc_info=True)
        return pd.DataFrame()


def _load_spliceai_data(spliceai_vcf_path: Path) -> Dict[str, Dict[str, str]]:
    """
    SpliceAI VCF 파일을 로드하여 variant별 SpliceAI 점수 추출
    
    Args:
        spliceai_vcf_path: SpliceAI 결과 VCF 파일 경로
    
    Returns:
        Dict[str, Dict[str, str]]: vid -> {'DS_AG': ..., 'DS_AL': ..., 'DS_DG': ..., 'DS_DL': ...} 매핑
    """
    logger.info(f"Loading SpliceAI data from: {spliceai_vcf_path}")
    
    spliceai_data = {}
    
    try:
        import gzip
        
        # gzip 압축 파일인지 확인
        if spliceai_vcf_path.suffix == '.gz':
            f = gzip.open(spliceai_vcf_path, 'rt', encoding='utf-8')
        else:
            f = open(spliceai_vcf_path, 'r', encoding='utf-8')
        
        try:
            for line in f:
                # 주석 라인 건너뛰기
                if line.startswith('#'):
                    continue
                
                fields = line.strip().split('\t')
                if len(fields) < 8:
                    continue
                
                chrom = fields[0].replace('chr', '').replace('Chr', '').replace('CHR', '')
                pos = fields[1]
                ref = fields[3]
                alt = fields[4]
                info = fields[7]
                
                # vid 생성 (chromosome:position:ref:alt 형식)
                vid = f"{chrom}:{pos}:{ref}:{alt}"
                
                # INFO 필드에서 SpliceAI 정보 추출
                # 형식: SpliceAI=SYMBOL|DS_AG|DS_AL|DS_DG|DS_DL|DP_AG|DP_AL|DP_DG|DP_DL
                spliceai_info = None
                for info_item in info.split(';'):
                    if info_item.startswith('SpliceAI='):
                        spliceai_info = info_item.replace('SpliceAI=', '')
                        break
                
                if spliceai_info:
                    # 파이프(|)로 구분된 값들 파싱
                    parts = spliceai_info.split('|')
                    if len(parts) >= 5:
                        # ALT|SYMBOL|DS_AG|DS_AL|DS_DG|DS_DL|DP_AG|DP_AL|DP_DG|DP_DL
                        spliceai_data[vid] = {
                            'DS_AG': parts[2] if len(parts) > 2 else '-',
                            'DS_AL': parts[3] if len(parts) > 3 else '-',
                            'DS_DG': parts[4] if len(parts) > 4 else '-',
                            'DS_DL': parts[5] if len(parts) > 5 else '-',
                        }
        
        finally:
            f.close()
        
        logger.info(f"Loaded {len(spliceai_data):,} SpliceAI entries")
        return spliceai_data
        
    except Exception as e:
        logger.error(f"Failed to load SpliceAI VCF file: {e}", exc_info=True)
        return {}


def _load_fastp_json(fastp_json_path: Path) -> Dict[str, Any]:
    """
    fastp JSON 파일을 읽고 파싱합니다.
    
    Args:
        fastp_json_path: fastp JSON 파일 경로
    
    Returns:
        Dict[str, Any]: fastp JSON 데이터 딕셔너리
    
    Note:
        이 함수는 fastp.json 파일을 읽는 틀만 제공합니다.
        실제 사용할 값은 추후 구현 시 결정됩니다.
    """
    fastp_data = {}
    
    try:
        with open(fastp_json_path, 'r', encoding='utf-8') as f:
            fastp_data = json.load(f)
        logger.info(f"Loaded fastp JSON data: {fastp_json_path}")
        
        # JSON 구조 확인 (디버깅용)
        if 'summary' in fastp_data:
            logger.debug(f"fastp JSON contains 'summary' section")
        if 'filtering_result' in fastp_data:
            logger.debug(f"fastp JSON contains 'filtering_result' section")
        if 'duplication' in fastp_data:
            logger.debug(f"fastp JSON contains 'duplication' section")
        if 'insert_size' in fastp_data:
            logger.debug(f"fastp JSON contains 'insert_size' section")

        fastp_data = {
            'summary': fastp_data['summary'],
            'read1_after_filtering': fastp_data['read1_after_filtering'],
            'read1_before_filtering': fastp_data['read1_before_filtering'],
            'read2_after_filtering': fastp_data['read2_after_filtering'],
            'read2_before_filtering': fastp_data['read2_before_filtering'],
            'duplication': fastp_data['duplication'],
        }
        
    except json.JSONDecodeError as e:
        logger.error(f"Failed to parse fastp JSON file {fastp_json_path}: {e}")
        fastp_data = {}
    except Exception as e:
        logger.error(f"Failed to read fastp JSON file {fastp_json_path}: {e}", exc_info=True)
        fastp_data = {}        
    
    return fastp_data


def _load_hs_metrics(hs_metrics_path: Path) -> Dict[str, Any]:
    """
    GATK CollectHsMetrics 출력 파일(.hs_metrics.txt)을 읽고 파싱합니다.
    
    Args:
        hs_metrics_path: hs_metrics.txt 파일 경로
    
    Returns:
        Dict[str, Any]: hs_metrics 데이터 딕셔너리
    """
    hs_metrics_data = {}
    
    try:
        with open(hs_metrics_path, 'r', encoding='utf-8') as f:
            lines = f.readlines()
        
        # METRICS CLASS 라인 찾기
        metrics_line_idx = None
        for idx, line in enumerate(lines):
            if line.startswith('## METRICS CLASS'):
                metrics_line_idx = idx
                break
        
        if metrics_line_idx is None:
            logger.warning(f"METRICS CLASS line not found in {hs_metrics_path}")
            return hs_metrics_data
        
        # 헤더 라인 찾기 (METRICS CLASS 다음 라인)
        if metrics_line_idx + 1 < len(lines):
            header_line = lines[metrics_line_idx + 1].strip()
            headers = header_line.split('\t')
            
            # 데이터 라인 찾기 (빈 라인 건너뛰기)
            data_line_idx = metrics_line_idx + 2
            while data_line_idx < len(lines):
                line = lines[data_line_idx].strip()
                if line and not line.startswith('#'):
                    data_line = line.split('\t')
                    # 헤더와 데이터 매핑
                    for i, header in enumerate(headers):
                        if i < len(data_line):
                            hs_metrics_data[header] = data_line[i]
                    break
                data_line_idx += 1
        
        logger.info(f"Loaded hs_metrics data: {hs_metrics_path}")
        logger.debug(f"Loaded {len(hs_metrics_data)} metrics from hs_metrics file")
        
    except Exception as e:
        logger.error(f"Failed to read hs_metrics file {hs_metrics_path}: {e}", exc_info=True)
        hs_metrics_data = {}
    
    return hs_metrics_data


def _load_samtools_stats(stats_path: Path) -> Dict[str, Any]:
    """
    samtools stats 출력 파일(.stats)을 읽고 파싱합니다.
    
    Args:
        stats_path: samtools stats 출력 파일 경로
    
    Returns:
        Dict[str, Any]: samtools stats 데이터 딕셔너리
    """
    logger.info(f"Loading samtools stats file: {stats_path}")
    stats_data = {}
    
    try:
        with open(stats_path, 'r', encoding='utf-8') as f:
            lines = f.readlines()
        
        # SN (Summary Numbers) 섹션 파싱
        for line in lines:
            line = line.strip()
            if line.startswith('SN\t'):
                # SN 형식: SN\t<tag>:\t<value>\t<description>
                parts = line.split('\t')
                if len(parts) >= 3:
                    tag = parts[1].strip(':')
                    value = parts[2]
                    stats_data[tag] = value
        
        logger.info(f"Loaded samtools stats data: {stats_path}")
        logger.debug(f"Loaded {len(stats_data)} metrics from samtools stats file")
        
    except Exception as e:
        logger.error(f"Failed to read samtools stats file {stats_path}: {e}", exc_info=True)
        stats_data = {}
    
    return stats_data

def _load_flagstat_data(flagstat_file: Path) -> Dict[str, Any]:
    """
    flagstat 파일을 읽고 파싱합니다.
    """
    logger.info(f"Loading flagstat file: {flagstat_file}")
    flagstat_data = {}
    try:
        with open(flagstat_file, 'r', encoding='utf-8') as f:
            lines = f.readlines()
        for line in lines:
            if 'properly paired' in line:
                flagstat_data['properly paired mapped'] = line.split()[0]            
    except Exception as e:
        logger.error(f"Failed to read flagstat file {flagstat_file}: {e}", exc_info=True)
        flagstat_data = {}
    return flagstat_data

def _load_umi_grouped_data(umi_grouped_data_tsv_file: Path) -> Dict[str, Any]:
    """
    umi_grouped_data.tsv 파일을 읽고 파싱합니다.
    """
    df = pd.read_csv(umi_grouped_data_tsv_file, sep='\t')

    # 총 분자(Family) 개수
    total_families = df['count'].sum()

    # 총 리드(Read) 개수 = 분자 개수 * 사이즈
    total_reads = (df['family_size'] * df['count']).sum()

    mean_family_size = total_reads / total_families

    umi_grouped_data = {
        'total_families': total_families,
        'mean_family_size': mean_family_size
    }
    return umi_grouped_data

def _load_umi_extracted_algined_merged_marked_duplicated_metrics(umi_extracted_algined_merged_marked_duplicated_metrics_file: Path) -> Dict[str, Any]:
    """
    umi_extracted_algined_merged_marked_duplicated_metrics.txt 파일을 읽고 파싱합니다.
    """
    ## METRICS CLASS	picard.sam.DuplicationMetrics
    ## LIBRARY	UNPAIRED_READS_EXAMINED	READ_PAIRS_EXAMINED	SECONDARY_OR_SUPPLEMENTARY_RDS	UNMAPPED_READS	UNPAIRED_READ_DUPLICATES	READ_PAIR_DUPLICATES	READ_PAIR_OPTICAL_DUPLICATES	PERCENT_DUPLICATION	ESTIMATED_LIBRARY_SIZE
    ##Unknown Library	0	22124914	92372	0	0	10009982	19157	0.45243	16336972
    logger.info(f"Loading umi_extracted_algined_merged_marked_duplicated_metrics file: {umi_extracted_algined_merged_marked_duplicated_metrics_file}")
    umi_extracted_algined_merged_marked_duplicated_metrics_data = {}
    try:
        with open(umi_extracted_algined_merged_marked_duplicated_metrics_file, 'r', encoding='utf-8') as f:
            lines = f.readlines()
        for line in lines:
            if line.startswith('LIBRARY'):
                header_line = line.strip().split('\t')
            if line.startswith('Unknown Library'):
                data_line = line.strip().split('\t')
                for i, header in enumerate(header_line):
                    umi_extracted_algined_merged_marked_duplicated_metrics_data[header] = data_line[i]
                break
    except Exception as e:
        logger.error(f"Failed to read umi_extracted_algined_merged_marked_duplicated_metrics file {umi_extracted_algined_merged_marked_duplicated_metrics_file}: {e}", exc_info=True)
        umi_extracted_algined_merged_marked_duplicated_metrics_data = {}
    logger.info(f"Loaded umi_extracted_algined_merged_marked_duplicated_metrics data: {umi_extracted_algined_merged_marked_duplicated_metrics_file}")
    return umi_extracted_algined_merged_marked_duplicated_metrics_data

def _load_verifybamid_selfsm(verifybamid_file_path: Path, sample_name: str) -> Dict[str, Any]:
    """
    verifybamid.selfSM 파일을 읽고 FREEMIX 값을 추출합니다.
    
    Args:
        verifybamid_file_path: verifybamid.selfSM 파일 경로
        sample_name: 샘플 ID (파일에서 해당 샘플 찾기)
    
    Returns:
        Dict[str, Any]: verifybamid 데이터 딕셔너리
        - freemix: FREEMIX 값 (백분율로 변환)
        - raw_data: 원본 데이터 딕셔너리
    """
    verifybamid_data = {
        "freemix": '',
        "raw_data": {}
    }
    
    logger.info(f"Loading verifybamid.selfSM file: {verifybamid_file_path}")
    try:
        # TSV 파일 읽기
        verifybamid_df = pd.read_csv(verifybamid_file_path, sep='\t')
        #df to json
        verifybamid_data = verifybamid_df.to_dict(orient='records')[0]   
        logger.info(f"Loaded verifybamid.selfSM file: {verifybamid_file_path}")
        return verifybamid_data
    except Exception as e:
        logger.error(f"Failed to read verifybamid.selfSM file {verifybamid_file_path}: {e}", exc_info=True)
        return {}

def _load_art_deco(art_deco_file_path: Path, sample_name: Optional[str] = None) -> Dict[str, Any]:
    """
    ART-DeCo Long Report TSV 파일을 pandas DataFrame으로 읽고 파싱합니다.
    
    Args:
        art_deco_file_path: ART-DeCo Long Report TSV 파일 경로
        sample_name: 특정 샘플 ID (선택적, 지정 시 해당 샘플의 값만 추출)
    
    Returns:
        Dict[str, Any]: ART-DeCo 데이터 딕셔너리
        - samples: 샘플 이름 리스트
        - data: 각 메트릭별 샘플별 값 딕셔너리
        - sample_value: 특정 샘플의 "% homozygous variants compatible with contamination" 값 (sample_name 지정 시)
    """
    
    logger.info(f"Loading ART-DeCo file: {art_deco_file_path}")

    try:
        art_deco_data = {}

        # TSV 파일을 pandas DataFrame으로 읽기
        # 첫 번째 컬럼이 메트릭 이름이고, 첫 번째 행이 샘플 ID 헤더
        df = pd.read_csv(art_deco_file_path, sep='\t', index_col=0, header=0)                        
        logger.info(f"Loaded ART-DeCo file: {art_deco_file_path}")

        if sample_name in df.index:
            for metric_name in df.index:
                art_deco_data[metric_name] = df.loc[metric_name, sample_name]
        
            logger.info(f"Loaded ART-DeCo file: {art_deco_file_path}")
            return art_deco_data
        else :
            logger.error(f"Sample {sample_name} not found in ART-DeCo file {art_deco_file_path}")
            return {}
        
    except Exception as e:
        logger.error(f"Failed to read ART-DeCo file {art_deco_file_path}: {e}", exc_info=True)
        return {}


def _load_mane_summary(mane_file_path: Path) -> pd.DataFrame:
    """
    MANE summary 파일을 로드
    
    Args:
        mane_file_path: MANE summary 파일 경로
    
    Returns:
        pd.DataFrame: MANE summary DataFrame
    """
    try:
        mane_df = pd.read_csv(mane_file_path, sep='\t')
        logger.info(f"Loaded MANE summary: {len(mane_df)} entries")
        return mane_df
    except Exception as e:
        logger.error(f"Failed to load MANE summary: {e}", exc_info=True)
        return pd.DataFrame()


def _parse_nirvana_json(nirvana_json_file: Path, mane_df: pd.DataFrame = None, cancer_gene_list_df: pd.DataFrame = None, pipeline = None, spliceai_data: Dict[str, Dict[str, str]] = None, vep_data: pd.DataFrame = None, revel_data: pd.DataFrame = None) -> pd.DataFrame:
    """
    Nirvana JSON 데이터를 파싱하여 DataFrame으로 변환
    
    Args:
        nirvana_json_file: Nirvana JSON 데이터 딕셔너리
        mane_df: MANE summary DataFrame (선택)
        cancer_gene_list_df: ONC-KB cancer gene list DataFrame (선택)
        pipeline: NGSPipeline 인스턴스 (선택, config 정보 접근용)
    
    Returns:
        pd.DataFrame: 변이 정보를 담은 DataFrame
    """
    with gzip.open(nirvana_json_file, 'rt', encoding='utf-8') as f:
        nirvana_data = json.load(f)
    logger.info(f"Loaded Nirvana JSON: {len(nirvana_data['positions'])} variants")

    rows = []
    positions = nirvana_data.get("positions", [])
    for pos_data in positions:
        # 기본 위치 정보
        # variants 배열 처리
        variants = pos_data.get('variants', [])
        # 각 variant에 대해 행 생성
        for var_data in variants:
            row = {}
            # 기본 위치 정보 (템플릿 컬럼 이름에 맞춤)
            row['Tier'] = ''
            row['Oncogenecity'] = ''
            row['Chromosome'] = 'chr' + pos_data.get('chromosome', '')
            row['Position'] = pos_data.get('position', '')
            row['Ref Allele'] = pos_data.get('refAllele', '')
            row['Alt Allele'] = pos_data.get('altAlleles', [''])[0]
            row['Variant Type'] = var_data.get('variantType', '')
            row['Total Depth'] = '-'
            row['Alt Depth'] = '-'
            row['Variant Frequency'] = '-'
            row['HGVSg'] = f"{row['Chromosome']}:g.{row['Position']}{row['Ref Allele']}>{row['Alt Allele']}" # 1:g.65304799A>C

            # vid 생성 (VEP와 조인용): chromosome:position:ref:alt
            # 주의: chromosome 형식이 다를 수 있으므로 (chr1 vs 1) 정규화 필요
            chrom = str(row['Chromosome']).replace('chr', '').replace('Chr', '').replace('CHR', '')
            row['vid'] = f"{chrom}:{row['Position']}:{row['Ref Allele']}:{row['Alt Allele']}"
            
            # variant 레벨 정보 (gnomad, cosmic, dbsnp 등) - 템플릿 형식에 맞춤
            gnomad = var_data.get('gnomad', {})
            if isinstance(gnomad, dict):                
                # gnomAD_2.1 정보
                row['gnomAD_2.1 AN'] = gnomad.get('allAn', '-')
                row['gnomAD_2.1 AC'] = gnomad.get('allAc', '-')
                row['gnomAD_2.1 AF'] = gnomad.get('allAf', '-')
                
                # gnomAD_2.1 EAS 정보
                row['gnomAD_2.1 EAS AN'] = gnomad.get('easAn', '-')
                row['gnomAD_2.1 EAS AC'] = gnomad.get('easAc', '-')
                row['gnomAD_2.1 EAS AF'] = gnomad.get('easAf', '-')
                
            else:
                row['gnomAD_2.1 AN'] = '-'
                row['gnomAD_2.1 AC'] = '-'
                row['gnomAD_2.1 AF'] = '-'
                row['gnomAD_2.1 EAS AN'] = '-'
                row['gnomAD_2.1 EAS AC'] = '-'
                row['gnomAD_2.1 EAS AF'] = '-'
            
            # onekg AF 
            row['onekg AF'] = var_data.get('oneKg', {}).get('allAf', '') if var_data.get('oneKg', {}) else '-'
            
            row['COSMIC ID'] = '-'
            row['COSMIC Sample Count'] = '-'
            cosmics = var_data.get('cosmic', [])
            for cosmic in cosmics:
                if cosmic['refAllele'] == row['Ref Allele'] and cosmic['altAllele'] == row['Alt Allele']:
                    row['COSMIC ID'] = cosmic['id']
                    row['COSMIC Sample Count'] = cosmic['numSamples']
                    break
            
            row['dbSNP ID'] = '-'
            dbsnp = var_data.get('dbsnp', [])            
            row['dbSNP ID'] = '; '.join(dbsnp)
            
            # 템플릿에 있지만 현재 데이터에는 없는 필드들
            row['Cytogenetic Band'] = pos_data.get('cytogeneticBand', '-')  # 나중에 계산 필요
            row['Filters'] = pos_data.get('filters', '-')
            row['MUTECT_FILTERS'] = '-'
            row['VARSCAN_FILTERS'] = '-'
            
            # SpliceAI 점수 초기화
            if row['vid'] in spliceai_data:
                row['DS_AG'] = spliceai_data[row['vid']].get('DS_AG', '-')
                row['DS_AL'] = spliceai_data[row['vid']].get('DS_AL', '-')
                row['DS_DG'] = spliceai_data[row['vid']].get('DS_DG', '-')
                row['DS_DL'] = spliceai_data[row['vid']].get('DS_DL', '-')
            else :
                row['DS_AG'] = '-'
                row['DS_AL'] = '-'
                row['DS_DG'] = '-'
                row['DS_DL'] = '-'
            
            transcript_dict = defaultdict(list)
            transcript_list = []
            # transcripts 배열 처리 (MANE 우선순위에 따라 선택)
            transcripts = var_data.get('transcripts', [])
            for transcript in transcripts: 
                hgnc = transcript['hgnc']
                result = mane_df.loc[(mane_df['symbol'] == hgnc) & (mane_df['RefSeq_nuc'] == transcript['transcript']), ['RefSeq_nuc', 'MANE_status', 'chr_strand']]                        
                if result.empty : 
                    mane_status = 'False'
                    chr_strand = '?'
                else :
                    mane_status = result['MANE_status'].values[0]
                    chr_strand = result['chr_strand'].values[0]
                transcript_dict[hgnc].append((transcript, mane_status, chr_strand))
            
            for hgnc in transcript_dict:
                if len(transcript_dict[hgnc]) == 1:
                    transcript_list.append(transcript_dict[hgnc][0])
                else :
                    mane_select_tx = [x for x in transcript_dict[hgnc] if x[1] == 'MANE Select']
                    if mane_select_tx:
                        transcript_list.append(mane_select_tx[0])                                
                    else :
                        mane_plus_tx = [x for x in transcript_dict[hgnc] if x[1] == 'MANE Plus Clinical']
                        if mane_plus_tx:
                            transcript_list.append(mane_plus_tx[0])
                        else :
                            transcript_list.append(transcript_dict[hgnc][0])            

            for transcript, mane_status, chr_strand in transcript_list:
                # 각 transcript마다 독립적인 row 복사본 생성 (variant 레벨 정보는 공유)
                transcript_row = row.copy()
                
                # transcript에 맞는 REVEL 점수 추출
                # 같은 vid에 대해 여러 transcript/amino acid 조합이 있을 수 있음 (정상)
                transcript_row['REVEL'] = '-'
                if row['vid'] in revel_data.index:
                    revel_rows = revel_data.loc[row['vid']]
                    # 단일 행인 경우 Series로 반환되므로 DataFrame으로 변환
                    # 여러 행인 경우는 이미 DataFrame이므로 그대로 사용
                    if isinstance(revel_rows, pd.Series):
                        revel_rows = revel_rows.to_frame().T
                    
                    # 여러 행 중에서 현재 transcript의 amino acid와 일치하는 것 찾기
                    for index, revel_row in revel_rows.iterrows():
                        if 'aminoAcids' in transcript:
                            transcript_aminoacids = transcript['aminoAcids'].split('/')
                            if len(transcript_aminoacids) == 2:
                                if revel_row['aaref'] == transcript_aminoacids[0] and revel_row['aaalt'] == transcript_aminoacids[1]:
                                    transcript_row['REVEL'] = revel_row['REVEL']
                                    break
                
                # transcript에 맞는 VEP 점수 추출 (NMD 때문에)                
                if transcript_row['vid'] in vep_data.index:
                    matched_row = vep_data.loc[transcript_row['vid']]
                else :
                    matched_row = vep_data.loc[vep_data['HGVSg'] == transcript_row['HGVSg']]

                transcript_row['FILTERS_MUTECT2'] = '-'
                transcript_row['FILTERS_VARSCAN2'] = '-'
                transcript_row['FILTERS_STRELKA2'] = '-'
                transcript_row['FILTERS_DEEPSOMATIC'] = '-'
                transcript_row['TLOD'] = '-'
                transcript_row['MPOS'] = '-'
                transcript_row['MBQ'] = '-'
                transcript_row['MUTECT2'] = '-'
                transcript_row['Caller_INFO'] = '-'
                transcript_row['VARSCAN2'] = '-'
                transcript_row['STRELKA2'] = '-'
                transcript_row['Caller'] = '-'
                transcript_row['gnomAD_4.1 AF'] = '-'
                transcript_row['NMD'] = '-'
                if not matched_row.empty:
                    transcript_row['MUTECT2'] = matched_row['MUTECT2']
                    transcript_row['Caller_INFO'] = matched_row['Caller_INFO']
                    transcript_row['VARSCAN2'] = matched_row['VARSCAN2']
                    transcript_row['STRELKA2'] = matched_row['STRELKA2']
                    transcript_row['Caller'] = matched_row['Caller']
                    transcript_row['Total Depth'] = matched_row['Total Depth']
                    transcript_row['Alt Depth'] = matched_row['Alt Depth']
                    transcript_row['Variant Frequency'] = matched_row['Variant Frequency']
                    transcript_row['FILTERS_MUTECT2'] = matched_row['FILTERS_MUTECT2']
                    transcript_row['FILTERS_VARSCAN2'] = matched_row['FILTERS_VARSCAN2']
                    transcript_row['FILTERS_STRELKA2'] = matched_row['FILTERS_STRELKA2']
                    transcript_row['FILTERS_DEEPSOMATIC'] = matched_row['FILTERS_DEEPSOMATIC']
                    for i in matched_row['Caller_INFO'].split(';'):
                        if 'TLOD' in i:
                            transcript_row['TLOD'] = round(float(i.split('=')[1]), 2)
                        elif 'MPOS' in i:
                            transcript_row['MPOS'] = i.split('=')[1]
                        elif 'MBQ' in i:
                            transcript_row['MBQ'] = i.split('=')[1]
                    if 'hgvsc' in transcript:
                        for csq in matched_row['CSQs'] :
                            transcript_row['gnomAD_4.1 AF'] = csq['gnomADg_AF']
                            if transcript['hgvsc'] == csq['HGVSc']:
                                transcript_row['NMD'] = csq['NMD']
                                break
                else :
                    logger.info(f"No matched row found for transcript: {transcript_row['vid']}")

                transcript_row['HGNC'] = transcript['hgnc']
                if not transcript_row['HGNC'] in pipeline.config['Target_genes']['Myeloid']:
                    continue
                transcript_row['Gene Type'] = cancer_gene_list_df.loc[transcript_row['HGNC'], 'Gene Type'] if cancer_gene_list_df is not None and transcript_row['HGNC'] in cancer_gene_list_df.index else '-'
                transcript_row['Consequence'] = ', '.join(transcript.get('consequence', []))
                transcript_row['HGVSc'] = transcript.get('hgvsc', '')
                transcript_row['HGVSp'] = transcript.get('hgvsp', '')
                transcript_row['Strand'] = chr_strand if chr_strand != '?' else ''
                if 'exons' in transcript:
                    exons = transcript['exons']
                else:
                    if 'introns' in transcript:
                        exons = '(' + transcript['introns'] + ')'
                    else:
                        exons = '-'
                transcript_row['Affected Exon(Intron)'] = exons
                transcript_row['MANE_Status'] = mane_status
                # ClinVar 정보 (transcript 레벨에 있을 수도 있음)
                transcript_row['Clinvar Germline Classfication'] = '-'
                transcript_row['Clinvar Germline Review Status'] = '-'
                transcript_row['Clinvar Oncogenicity Classfication'] = '-'
                transcript_row['Clinvar Oncogenicity Review Status'] = '-'
                transcript_row['Clinvar Accession'] = '-'
                clinvars = var_data.get('clinvar', [])                
                for clinvar in clinvars:
                    if clinvar['refAllele'] == transcript_row['Ref Allele'] and clinvar['altAllele'] == transcript_row['Alt Allele']:
                        transcript_row['Clinvar Germline Classfication'] = (clinvar['classifications']['germlineClassification']['classification'] if 'classifications' in clinvar and 'germlineClassification' in clinvar['classifications'] else '-')
                        transcript_row['Clinvar Germline Review Status'] = (clinvar['classifications']['germlineClassification']['reviewStatus'] if 'classifications' in clinvar and 'germlineClassification' in clinvar['classifications'] else '-')
                        transcript_row['Clinvar Oncogenicity Classfication'] = (clinvar['classifications']['oncogenicityClassification']['classification'] if 'classifications' in clinvar and 'oncogenicityClassification' in clinvar['classifications'] else '-')
                        transcript_row['Clinvar Oncogenicity Review Status'] = (clinvar['classifications']['oncogenicityClassification']['reviewStatus'] if 'classifications' in clinvar and 'oncogenicityClassification' in clinvar['classifications'] else '-')
                        transcript_row['Clinvar Accession'] = (clinvar['accession'] if 'accession' in clinvar else '')                        
                        break                                                
            
                rows.append(transcript_row)
    
    if not rows:
        return pd.DataFrame()
    
    df = pd.DataFrame(rows)
    logger.info(f"Nirvana DataFrame: {df.head()}")
    return df


def sync_final_results_to_share(
    pipeline,
    files_to_sync: List[Path],
    run_id: Optional[str] = None
) -> bool:
    """
    최종 결과 파일들을 지정된 위치로 rsync
    
    Args:
        pipeline: NGSPipeline 인스턴스
        files_to_sync: 복사할 파일 경로 리스트
        run_id: Run ID (None이면 run_dir의 마지막 디렉토리 이름 사용)
    
    Returns:
        bool: 성공 여부
    """
    if not files_to_sync:
        logger.warning("No files to sync")
        return False
    
    # run_id 결정
    if run_id is None:
        # run_dir의 마지막 디렉토리 이름을 run_id로 사용
        run_id = pipeline.run_dir.name
    
    # 대상 디렉토리 경로
    target_base = Path("/Storage01/share/혈액암/● 검사 결과")
    target_dir = target_base / run_id
    
    # 대상 디렉토리 생성
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        import os
        os.chmod(target_dir, 0o775)
        logger.info(f"Target directory created/verified: {target_dir}")
    except Exception as e:
        logger.error(f"Failed to create target directory {target_dir}: {e}")
        return False
    
    # rsync로 파일 복사
    success_count = 0
    failed_files = []
    
    for file_path in files_to_sync:
        logger.info(f"Syncing {file_path.name} to {target_dir}")
        try:
            # rsync 명령어 실행
            # -a: archive mode (permissions, timestamps 등 보존)
            # -v: verbose
            # --progress: 진행 상황 표시
            rsync_cmd = [
                'rsync',
                '-av',
                '--progress',
                str(file_path),
                str(target_dir / file_path.name)
            ]
            
            logger.info(f"Syncing {file_path.name} to {target_dir}")
            result = subprocess.run(
                rsync_cmd,
                capture_output=True,
                text=True,
                check=True
            )
            
            logger.info(f"Successfully synced {file_path.name}")
            logger.debug(f"rsync output: {result.stdout}")
            success_count += 1
            
        except subprocess.CalledProcessError as e:
            logger.error(f"rsync failed for {file_path.name}: {e}")
            logger.error(f"rsync stderr: {e.stderr}")
            failed_files.append(str(file_path))
        except Exception as e:
            logger.error(f"Unexpected error syncing {file_path.name}: {e}")
            failed_files.append(str(file_path))
    
    if success_count == len(files_to_sync):
        logger.info(f"All {success_count} file(s) synced successfully to {target_dir}")
        return True
    else:
        logger.warning(f"Synced {success_count}/{len(files_to_sync)} files. Failed: {failed_files}")
        return False

def _parse_flt3_itd_data(flt3_itd_file: Path) -> Dict[str, Any]:
    """
    FLT3-ITD 데이터 로드
    
    Args:
        flt3_itd_file: FLT3-ITD VCF 파일 경로
    
    Returns:
        DataFrame: FLT3-ITD 데이터
    """
    flt3_itd_data = pd.DataFrame()
    data_rows = []
    import os  
    if not os.path.exists(flt3_itd_file):
        return None
    #CHROM  POS     ID      REF     ALT     QUAL    FILTER  INFO    FORMAT  SAMPLE_NAME
    with pysam.VariantFile(flt3_itd_file) as vcf:        
        sample_name = list(vcf.header.samples)[0]
        for record in vcf:
            data_row = {
                'CHROM': record.chrom,
                'POS': record.pos,
                'ID': record.id if record.id else '.',
                'REF': record.ref,
                'ALT': ",".join(record.alts) if record.alts else '.',
                'QUAL': record.qual,
                'FILTER': ";".join(record.filter) if record.filter else '.',
            }
            for key, val in record.info.items():
                col_name = f"INFO_{key}"
                data_row[col_name] = val
            
            sample_data = record.samples[sample_name]
            for fmt_key, fmt_val in sample_data.items():
                col_name = f"FORMAT_{fmt_key}"
                data_row[col_name] = fmt_val
            data_rows.append(data_row)

        flt3_itd_data = pd.DataFrame(data_rows)
        if flt3_itd_data.empty:
            logger.warning(f"No data found in FLT3-ITD VCF file: {flt3_itd_file}")
            return None

        fixed_cols = ["CHROM", "POS", "ID", "REF", "ALT", "QUAL", "FILTER"]
        other_cols = [c for c in flt3_itd_data.columns if c not in fixed_cols]
        info_cols = sorted([c for c in other_cols if c.startswith("INFO_")])
        sample_cols = sorted([c for c in other_cols if not c.startswith("INFO_")])
        final_cols = fixed_cols + info_cols + sample_cols
            
        final_cols = [c for c in final_cols if c in flt3_itd_data.columns]
        flt3_itd_data = flt3_itd_data[final_cols]

    return flt3_itd_data

def _parse_cnvkit_vcf(cnvkit_vcf_file: Path) -> Dict[str, Any]:
    """
    CNVkit VCF 파싱
    """
    cnvkit_data = {}
    return cnvkit_data

def run_tp53_analysis(pipeline) -> None:
    """
    TP53 유전자(chr17) 영역의 VCF를 스캔하여 BAF Plot을 그리고 파일로 저장합니다.

    Args:
        vcf_path: 입력 VCF 파일 경로 (Path 또는 str).
        output_filename: 저장할 이미지 파일명 (기본값: TP53_BAF_Plot.png).
    """
    vcf_path = pipeline.umi_deduped_clipov_sorted_baf_vcf_file
    output_filename = pipeline.tp53_baf_plot_file
    # -----------------------------------------------------------
    # [설정] TP53 분석을 위한 고정 파라미터 (함수 내장)
    # -----------------------------------------------------------
    TARGET_CHROM = "17"
    REGION_START = 7455000
    REGION_END = 7705500
    GENE_NAME = f"TP53 (NM_000546.6)"

    # TP53 엑손 구조 (hg19); (Start, End, Strand, Label)
    EXON_LIST = [
        (7571720, 7572927, -1, "Exon 11"),
        (7573927, 7574033, -1, "Exon 10"),
        (7576853, 7576926, -1, ""),
        (7577019, 7577155, -1, ""),
        (7577499, 7577608, -1, "Exon 7"),
        (7578190, 7578289, -1, ""),
        (7578371, 7578554, -1, "Exon 5"),
        (7579312, 7579590, -1, "Exon 4"),
        (7579700, 7579721, -1, ""),
        (7579839, 7579940, -1, ""),
        (7590695, 7590808, -1, "Exon 1")
    ]

    # -----------------------------------------------------------
    # 1. VCF 전체 스캔 (Linear Scan)
    # -----------------------------------------------------------
    logger.info("Reading VCF: %s", vcf_path)

    if not vcf_path.exists():
        raise FileNotFoundError(f"[Error] 파일을 찾을 수 없습니다: {vcf_path}")

    baf_data = []
    count = 0

    with pysam.VariantFile(str(vcf_path)) as vcf:
        for record in vcf:
            # 1. 염색체 비교 (chr17 vs 17 정규화)
            chrom_norm = str(record.chrom).replace("chr", "").replace("Chr", "").replace("CHR", "")
            if chrom_norm != TARGET_CHROM:
                continue

            # 2. 범위 밖 패스
            if record.pos < REGION_START or record.pos > REGION_END:
                continue

            # 3. 샘플이 없거나 AD 없으면 스킵
            if len(record.samples) == 0:
                continue
            sample = record.samples[0]
            if "AD" not in sample:
                continue

            ad = sample["AD"]
            if not isinstance(ad, tuple) or len(ad) < 2:
                continue

            ref = ad[0] if ad[0] is not None else 0
            alt = ad[1] if ad[1] is not None else 0
            depth = ref + alt

            if depth < 10:
                continue

            baf = alt / depth
            baf_data.append({"pos": record.pos, "baf": baf})
            count += 1

    if count == 0:
        raise ValueError(
            f"[Error] {TARGET_CHROM}:{REGION_START}-{REGION_END} 구간에 변이가 없습니다."
        )

    logger.info("Found %d variants. Generating plot...", count)
    df = pd.DataFrame(baf_data)
    # NaN/Inf 제거 (matplotlib "Axis limits cannot be NaN or Inf" 방지)
    df = df.replace([float("inf"), float("-inf")], pd.NA).dropna(subset=["pos", "baf"])
    df = df[(df["baf"] >= 0) & (df["baf"] <= 1)]
    if len(df) == 0:
        raise ValueError(
            f"[Error] {TARGET_CHROM}:{REGION_START}-{REGION_END} 구간에 유효한 BAF 데이터가 없습니다."
        )

    # -----------------------------------------------------------
    # 2. 그리기 (축 한계를 항상 유한값으로 직접 설정해 NaN/Inf 에러 방지)
    # -----------------------------------------------------------
    x_min = float(REGION_START)
    x_max = float(REGION_END)
    y_min_baf = -0.1
    y_max_baf = 1.1

    fig, (ax1, ax2) = plt.subplots(
        2, 1, figsize=(12, 7), sharex=False,
        gridspec_kw={"height_ratios": [3, 1]}
    )

    # 상단: BAF Scatter (먼저 축 한계 설정 후 그리기)
    ax1.set_xlim(x_min, x_max)
    ax1.set_ylim(y_min_baf, y_max_baf)
    ax1.scatter(df["pos"], df["baf"], s=20, c="black", alpha=0.6)
    for y in [0, 0.5, 1]:
        ax1.axhline(y, c="red", ls=":", alpha=0.4)
    ax1.set_ylabel("BAF")
    ax1.set_title(f"{GENE_NAME} LOH Analysis ({TARGET_CHROM}:{REGION_START}-{REGION_END})", fontweight="bold")
    ax1.grid(True, ls="--", alpha=0.3)

    # 하단: Gene Model (matplotlib로 직접 그려 dna_features_viewer 축 한계 이슈 회피)
    ax2.set_xlim(x_min, x_max)
    ax2.set_ylim(0.0, 1.0)
    y_center = 0.5
    bar_height = 0.4
    for start, end, _strand, label in EXON_LIST:
        ax2.barh(y_center, end - start, left=start, height=bar_height, color="#ccccff", edgecolor="gray")
        if label:
            ax2.text((start + end) / 2, y_center, label, ha="center", va="center", fontsize=8)
    ax2.set_yticks([])
    ax2.set_xlabel(f"Position ({TARGET_CHROM})")

    plt.tight_layout()
    plt.savefig(output_filename, dpi=300)
    plt.close()

    logger.info("TP53 BAF plot saved: %s", output_filename)

    return 
    
def gather_final_results(
    pipeline,
    sample_name: str,
) -> Dict[str, Path]:
    """
    분석 결과를 수집하여 최종 리포트 파일 생성
    
    Args:
        pipeline: NGSPipeline 인스턴스
        sample_name: 샘플 ID
        vep_vcf: VEP annotation 결과 VCF 파일 경로 (선택)
        nirvana_json: Nirvana annotation 결과 JSON 파일 경로 (선택)
    
    Returns:
        Dict[str, Path]: 생성된 최종 파일 경로 딕셔너리
    """
    logger.info(f"Gathering final results for sample: {sample_name}")
    
    # MANE summary 파일 경로
    mane_file = pipeline.reference_dir / pipeline.config['reference']['mane_summary_file']
    
    
    # 결과 딕셔너리 초기화
    result_data = {
        "sample_name": sample_name,
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "input_files": {
            "vep_vcf_file": pipeline.vep_vcf,
            "nirvana_json_file": str(pipeline.nirvana_json_prefix) + ".json.gz",
            "mane_summary_file": pipeline.reference_dir / pipeline.config['reference']['mane_summary_file'],
            "oncokb_cancer_gene_list_file": pipeline.reference_dir / pipeline.config['reference']['oncokb_cancer_gene_list_file'],
            "revel_with_transcript_ids_file": pipeline.reference_dir / pipeline.config['reference']['revel_with_transcript_ids_file'],
            "fastp_json_file": pipeline.umi_extracted_trimmed_json,
            "hs_metrics_file_umi": pipeline.umi_deduped_clipov_sorted_hs_metrics_file,            
            "umi_aligned_samtools_stats_file": pipeline.umi_aligned_samtools_stats_file,
            "umi_deduped_clipov_sorted_samtools_stats_file": pipeline.umi_deduped_clipov_sorted_samtools_stats_file,
            "verifybamid_file": str(pipeline.verifybamid_output_prefix) + ".selfSM",
            "art_deco_file": pipeline.base_qc_dir / "art_deco_ART-DeCo_Long_Report.tsv",
            "spliceai_vcf_file": pipeline.spliceai_vcf,
            "flt3_itd_file": f"{str(pipeline.flt3_itd_dir)}/{sample_name}_umi_deduped_clipov_sorted_FLT3_ITD.vcf" ,
            "pindel_vcf_file": pipeline.pindel_vcf,
            "cnvkit_vcf_file": pipeline.cnvkit_vcf,
        },
        "output_files": {
            "final_excel": str(pipeline.final_excel),
            "final_json": str(pipeline.final_json),
            "summary_txt": str(pipeline.summary_txt)
        },
        "data": {},
        "excel_sheets": {
            "qc": {
                "sample_id": sample_name,
                "patient_name": '',
                "exam_name": '',
                "sex": ['?','?'],
                "Freemix (%)": '',
                "Art-Deco (%)": '',
                "Total PF Reads (Count)": '',
                "PCT Q30 R1 (%)": '',
                "PCT Q30 R2 (%)": '',
                "PCT Q30 (%)": '',
                "Duplication (%)": '',                
                "Mapping (%)": '',
                "Ontarget (%)": '',
                "MEDIAN Insert Size (bp)": '',                
                "MEAN Family Size (Count)": '',
                "Unique Molecular (Count)": '',
                "Unique Molecular Mean Depth (X)": '',
                "PCT Target 100X (%)": '',
                "PCT Target 250X (%)": '',
                "Fold 80 Base Penalty": '',            
            },
            "Small_Variant_Total": [],
            "CNVs": [],
            "FLT3_ITD": [],
        }
    }

    # MANE summary 파일 로드
    mane_df = _load_mane_summary(mane_file)
    
    # ONC-KB cancer gene list 파일 로드    
    cancer_gene_list_df = pd.read_csv(result_data["input_files"]["oncokb_cancer_gene_list_file"], sep="\t")
    cancer_gene_list_df.set_index('Hugo Symbol', inplace=True)
    logger.info(f"Loaded ONC-KB cancer gene list: {len(cancer_gene_list_df)} genes")        
    
    # REVEL with transcript IDs 파일 로드 (TSO500 스타일: DataFrame으로 로드)    
    revel_data = _load_revel_data(result_data["input_files"]["revel_with_transcript_ids_file"])
    logger.info(f"Loaded REVEL data: {len(revel_data):,} entries")        
    
    # verifybamid.selfSM 파일 로드 (FREEMIX 값 추출)
    verifybamid_file = str(pipeline.verifybamid_output_prefix) + ".selfSM"
    verifybamid_data = _load_verifybamid_selfsm(verifybamid_file, sample_name)
    result_data["data"]["verifybamid"] = verifybamid_data
    result_data['excel_sheets']['qc']['Freemix (%)'] = verifybamid_data["FREEMIX"]*100 if 'FREEMIX' in verifybamid_data else ''

    # ART-DeCo 결과 파일 로드 (샘플과 상관없이 한 파일에 모든 샘플 정보 포함)
    art_deco_file = result_data["input_files"]["art_deco_file"]
    art_deco_data = _load_art_deco(art_deco_file, sample_name)
    result_data["data"]["art_deco"] = art_deco_data
    result_data['excel_sheets']['qc']['Art-Deco (%)'] = art_deco_data["Percentage of contamination by the contaminant"] if "Percentage of contamination by the contaminant" in art_deco_data else 'Nan'
    logger.info(f"Loaded ART-DeCo: {art_deco_file}")
    
    # fastp JSON 파일 로드 (QC 통계 정보)
    fastp_data = _load_fastp_json(result_data["input_files"]["fastp_json_file"])
    result_data["data"]["fastp"] = {
        "summary": fastp_data['summary'],
        "read1_after_filtering": fastp_data['read1_after_filtering'],
        "read1_before_filtering": fastp_data['read1_before_filtering'],
        "read2_after_filtering": fastp_data['read2_after_filtering'],
        "read2_before_filtering": fastp_data['read2_before_filtering'],
        "duplication": fastp_data['duplication'],
    }
    result_data['excel_sheets']['qc']['Total PF Reads (Count)'] = fastp_data['summary']['before_filtering']['total_reads']
    result_data['excel_sheets']['qc']['PCT Q30 R1 (%)'] = (fastp_data['read1_before_filtering']['q30_bases'] / fastp_data['read1_before_filtering']['total_bases']) * 100
    result_data['excel_sheets']['qc']['PCT Q30 R2 (%)'] = (fastp_data['read2_before_filtering']['q30_bases'] / fastp_data['read2_before_filtering']['total_bases']) * 100
    result_data['excel_sheets']['qc']['PCT Q30 (%)'] = (fastp_data['summary']['before_filtering']['q30_bases'] / fastp_data['summary']['before_filtering']['total_bases']) * 100

    umi_extracted_algined_merged_marked_duplicated_metrics_file = pipeline.umi_extracted_algined_merged_marked_duplicated_metrics_file    
    umi_extracted_algined_merged_marked_duplicated_metrics_data = _load_umi_extracted_algined_merged_marked_duplicated_metrics(umi_extracted_algined_merged_marked_duplicated_metrics_file)
    logger.info(f"Loaded umi_extracted_algined_merged_marked_duplicated_metrics data: {umi_extracted_algined_merged_marked_duplicated_metrics_data}")
    result_data['excel_sheets']['qc']['Duplication (%)'] = float(umi_extracted_algined_merged_marked_duplicated_metrics_data['PERCENT_DUPLICATION']) * 100
    
    umi_aligned_flagstat_file = pipeline.umi_aligned_flagstat_file
    flagstat_data = _load_flagstat_data(umi_aligned_flagstat_file)
    logger.info(f"Loaded flagstat data: {flagstat_data}")
    result_data["data"]["umi_aligned_flagstat"] = flagstat_data
    result_data['excel_sheets']['qc']['Mapping (%)'] = float(flagstat_data['properly paired mapped']) / float(fastp_data['summary']['after_filtering']['total_reads']) * 100

    # samtools stats 파일 로드 (aligned BAM 통계)
    umi_aligned_samtools_stats_file = result_data["input_files"]["umi_aligned_samtools_stats_file"]
    samtools_stats_data = _load_samtools_stats(umi_aligned_samtools_stats_file)
    result_data["data"]["umi_aligned_samtools_stats"] = samtools_stats_data    
    result_data['excel_sheets']['qc']['Ontarget (%)'] = float(samtools_stats_data['reads mapped']) / float(fastp_data['summary']['after_filtering']['total_reads']) * 100
    result_data['excel_sheets']['qc']['MEDIAN Insert Size (bp)'] = samtools_stats_data['insert size average']    

    umi_grouped_data_tsv_file = pipeline.umi_grouped_data_tsv
    umi_groupped_data = _load_umi_grouped_data(umi_grouped_data_tsv_file)
    result_data['excel_sheets']['qc']['MEAN Family Size (Count)'] = umi_groupped_data['mean_family_size']

    run_tp53_analysis(pipeline)
    # hs_metrics.txt 파일 로드 (GATK CollectHsMetrics 결과)
    # UMI 모드와 Non-UMI 모드 모두 확인
    hs_metrics_file = result_data["input_files"]["hs_metrics_file_umi"]                
    hs_metrics_data = _load_hs_metrics(hs_metrics_file)
    result_data["data"]["hs_metrics"] = hs_metrics_data    
    result_data['excel_sheets']['qc']['Unique Molecular (Count)'] = hs_metrics_data['TOTAL_READS']
    result_data['excel_sheets']['qc']['Unique Molecular Mean Depth (X)'] = hs_metrics_data['MEAN_TARGET_COVERAGE']
    result_data['excel_sheets']['qc']['PCT Target 100X (%)'] = float(hs_metrics_data['PCT_TARGET_BASES_100X']) * 100
    result_data['excel_sheets']['qc']['PCT Target 250X (%)'] = float(hs_metrics_data['PCT_TARGET_BASES_250X']) * 100
    result_data['excel_sheets']['qc']['Fold 80 Base Penalty'] = hs_metrics_data['FOLD_80_BASE_PENALTY']        

    # SpliceAI 결과 파일 로드
    spliceai_vcf_file = result_data["input_files"]["spliceai_vcf_file"]    
    spliceai_data = _load_spliceai_data(spliceai_vcf_file)
    logger.info(f"Loaded SpliceAI data: {len(spliceai_data):,} variants")
    
    
    # VEP VCF 파싱 (annotation 정보만 추출)
    vep_vcf_file = result_data["input_files"]["vep_vcf_file"]        
    vep_data = _parse_vep_vcf(vep_vcf_file)
    result_data["data"]["vep"] = vep_data
    
    # Nirvana JSON 파싱
    nirvana_json_file = result_data["input_files"]["nirvana_json_file"]
    nirvana_df = _parse_nirvana_json(nirvana_json_file, mane_df=mane_df, cancer_gene_list_df=cancer_gene_list_df, pipeline=pipeline, spliceai_data=spliceai_data, vep_data=vep_data, revel_data=revel_data)
    result_data['excel_sheets']['Small_Variant_Total'] = nirvana_df
    
    # pindel vcf 파싱
    pindel_vcf_file = result_data["input_files"]["pindel_vcf_file"]
    # pindel_data = _parse_vep_vcf(pindel_vcf_file)
    # result_data['excel_sheets']['pindel'] = pindel_data
    
    # FLT3-ITD-ext 파싱
    flt3_itd_file = result_data["input_files"]["flt3_itd_file"]
    flt3_itd_data = _parse_flt3_itd_data(flt3_itd_file)
    result_data['excel_sheets']['FLT3_ITD'] = flt3_itd_data
    
    # cnvkit vcf 파싱
    cnvkit_vcf_file = result_data["input_files"]["cnvkit_vcf_file"]
    cnvkit_data = _parse_cnvkit_vcf(cnvkit_vcf_file)
    result_data["data"]["cnvkit"] = cnvkit_data
    result_data['excel_sheets']['CNV'] = cnvkit_data

    # 엑셀 출력 컬럼 순서 정의 (사용자가 직접 수정 가능)
    # 이 순서대로 Excel 파일에 컬럼이 배치됩니다
    # 사용자가 이미 caller별 AD/DP 컬럼들을 포함했으므로 추가로 동적 생성하지 않음
    template_column_order = [
        # Tier 및 Oncogenecity 정보
        'Tier', 'Oncogenecity',
        # 기본 위치 정보
        'Chromosome', 'Position', 'Ref Allele', 'Alt Allele', 'Cytogenetic Band', 'Variant Type', 'Consequence',
        # Gene 및 Transcript 정보
        'MANE_Status', 'HGNC', 'Gene Type', 
        'HGVSc', 'HGVSp', 'HGVSg', 'Strand', 'Affected Exon(Intron)',
        # Depth 및 VAF 정보
        'Total Depth', 'Alt Depth', 'Variant Frequency', 
        'FILTERS_MUTECT2', 'FILTERS_VARSCAN2', 
        'Caller', 'TLOD', 'MPOS', 'MBQ',
        # Population frequency 정보
        'gnomAD_4.1 AF', 'gnomAD_2.1 AN', 'gnomAD_2.1 AC', 'gnomAD_2.1 AF',
        'gnomAD_2.1 EAS AN', 'gnomAD_2.1 EAS AC', 'gnomAD_2.1 EAS AF',
        'onekg AF', 'NMD',
        # ClinVar 정보
        'Clinvar Germline Classfication', 'Clinvar Germline Review Status',
        'Clinvar Oncogenicity Classfication', 'Clinvar Oncogenicity Review Status',
        'Clinvar Accession',
        # COSMIC 및 dbSNP
        'COSMIC ID', 'COSMIC Sample Count', 'dbSNP ID',
        # SpliceAI 정보
        'DS_AG', 'DS_AL', 'DS_DG', 'DS_DL',
        # 점수 정보
        'REVEL',
    ]
    
    # 최종 Excel 파일 생성 (템플릿 파일 사용)
    logger.info(f"Creating final Excel report: {pipeline.final_excel}")
        
    # 템플릿 파일 로드
    annotation_template_file = pipeline.reference_dir / pipeline.config['reference']['annotation_template_file']
    logger.info(f"Loading template file: {annotation_template_file}")
    wb = load_workbook(annotation_template_file)    
    batch_excel_sheet_list = ['QC', 'Small_Variant_Total', 'Small_Variant_Candidate', 'FLT3_ITD', 'BAF']    
    for sheet_name in wb.sheetnames:
        if sheet_name not in batch_excel_sheet_list:
            wb.remove(wb[sheet_name])

    if 'QC' in wb.sheetnames:
        ws_qc = wb['QC']
        for col_idx, col_name in enumerate(result_data['excel_sheets']['qc'].keys(), start=1):
            if isinstance(result_data['excel_sheets']['qc'][col_name], list):
                result_data['excel_sheets']['qc'][col_name] = ', '.join(result_data['excel_sheets']['qc'][col_name]) if result_data['excel_sheets']['qc'][col_name] else ''
            ws_qc.cell(row=4, column=1+col_idx, value=result_data['excel_sheets']['qc'][col_name])                        
        
    # 데이터 행 작성 (result_data["Small_Variant_Total"]에서 읽기)
    small_variant_data = result_data['excel_sheets']['Small_Variant_Total']

    # Small_Variant_Total 시트 확인 또는 생성
    if 'Small_Variant_Total' in wb.sheetnames:
        ws = wb['Small_Variant_Total']
        row_count = 2
        for col_idx, col_name in enumerate(template_column_order, start=1):
            ws.cell(row=1, column=col_idx, value=col_name)
        
    if 'Small_Variant_Candidate' in wb.sheetnames:
        ws_candidate = wb['Small_Variant_Candidate']
        row_count_candidate = 2
        for col_idx, col_name in enumerate(template_column_order, start=1):
            ws_candidate.cell(row=1, column=col_idx, value=col_name)
        
    candidate_filter_flag = False
    bad_filters_list = ['strand_bias', 'orientation', 'weak_evidence', 'contamination']

    for index, row in small_variant_data.iterrows():
        # 1. 일단 "건너뛸 필요 없음"으로 가정하고 시작
        skip_this_row = False
        
        # 2. 안쪽 루프: 나쁜 필터 문자열이 포함되어 있는지 검사
        for bad_filter in bad_filters_list:
            # 문자열 안에 bad_filter가 포함(in)되어 있는지 확인
            # (데이터에 NaN이 있을 수 있으니 안전하게 str()로 감싸는 것을 추천)
            if bad_filter in str(row['FILTERS_MUTECT2']) or bad_filter in str(row['FILTERS_VARSCAN2']):
                skip_this_row = True  # 나쁜 필터 발견! 스킵하겠다고 표시
                break  # 안쪽 루프는 더 볼 필요 없으니 즉시 탈출
        
        # 3. 바깥쪽 루프 제어: 아까 표시해둔 게 있으면 여기서 건너뜀
        if skip_this_row:
            logger.info(f"Skipping row {index} because of bad filters: {row['FILTERS_MUTECT2']} {row['FILTERS_VARSCAN2']}")
            continue  # 여기가 핵심! iterrows의 다음 행으로 넘어갑니다. 

        # candidate filter flag가 True일때 미포함
        for i in ['splice_region_variant', 'intron_variant', '3_prime_UTR_variant', '5_prime_UTR_variant', 'upstream_gene_variant', 'downstream_gene_variant', 'synonymous_variant']:
            if i in row['Consequence']:
                candidate_filter_flag = True                        
        for j in ['coding_sequence_variant', 'frameshift_variant', 'inframe_deletion', 'inframe_insertion', 'missense_variant', 'splice_acceptor_variant', 'splice_donor_variant', 'stop_gained']:
            if j in row['Consequence']:
                candidate_filter_flag = False
        if 'synonymous_variant' in row['Consequence'] and ((float(row['DS_AG']) if row['DS_AG'] != '-' else 1) >= 0.2 or (float(row['DS_AL']) if row['DS_AL'] != '-' else 1) >= 0.2 or (float(row['DS_DG']) if row['DS_DG'] != '-' else 1) >= 0.2 or (float(row['DS_DL']) if row['DS_DL'] != '-' else 1) >= 0.2):
            candidate_filter_flag = False                
        if 'Benign' in row['Clinvar Germline Classfication'] or 'Likely benign' in row['Clinvar Germline Classfication']:
            candidate_filter_flag = True
        if row['HGNC'] == 'ANKRD26' :
            candidate_filter_flag = False                
        if 'Pathogenic' in row['Clinvar Germline Classfication'] or 'Likely pathogenic' in row['Clinvar Germline Classfication'] or 'Pathogenic' in row['Clinvar Oncogenicity Classfication'] or 'Likely pathogenic' in row['Clinvar Oncogenicity Classfication'] or 'Oncogenic' in row['Clinvar Oncogenicity Classfication'] or 'Likely oncogenic' in row['Clinvar Oncogenicity Classfication']:
            candidate_filter_flag = False 

        for col_idx, col_name in enumerate(template_column_order, start=1):
            if isinstance(row[col_name], list):
                row[col_name] = ', '.join(row[col_name]) if row[col_name] else ''
            ws.cell(row=row_count, column=col_idx, value=row[col_name])    
           
            if not candidate_filter_flag:
                ws_candidate.cell(row=row_count_candidate, column=col_idx, value=row[col_name])

        row_count += 1
        if not candidate_filter_flag:
            row_count_candidate += 1

    if 'FLT3_ITD' in wb.sheetnames:
        logger.info(f"Writing FLT3_ITD sheet: {pipeline.flt3_itd_vcf}")
        flt3_ws = wb['FLT3_ITD']
        flt3_itd_df  = pd.DataFrame(columns=['Tier', 'Oncogenecity', 'Caller', 'Chromosome', 'Position', 'Ref Allele', 'Alt Allele', 'Filters', 'SVLEN', 'HGVSc', 'HGVSp', 'Total Depth', 'Alt Depth', 'Variant Frequency'])        

        #flt3_itd_data = result_data['excel_sheets']['FLT3_ITD']
        if pipeline.flt3_itd_vcf.exists():
            fl3_itd_vcf = pysam.VariantFile(pipeline.flt3_itd_vcf)
            for record in fl3_itd_vcf:
                tmp_df = pd.DataFrame([{
                    'Tier': '',
                    'Oncogenecity': '',
                    'Caller': 'FLT3_ITD_ext',
                    'Chromosome': record.chrom,
                    'Position': record.pos,
                    'Ref Allele': record.ref,
                    'Alt Allele': ",".join(record.alts) if record.alts else '.',
                    'Filters': ";".join(record.filter) if record.filter else '.',
                    'SVLEN': record.info.get('SVLEN', '.')[0],
                    'HGVSc': record.info.get('CDS', '.'),
                    'HGVSp': record.info.get('AA', '.'),
                    'Total Depth': record.info.get('RDP', '.'),
                    'Alt Depth': record.info.get('RVD', '.'),
                    'Variant Frequency': record.info.get('RAF', '.'),
                }])
                tmp_df.at[0, 'Variant Frequency'] = f"{float(tmp_df.at[0, 'Variant Frequency'])*100:.2f}"
                flt3_itd_df = pd.concat([flt3_itd_df, tmp_df], ignore_index=True)
        if pipeline.pindel_vep_vcf.exists():
            pindel_vep_vcf = pysam.VariantFile(pipeline.pindel_vep_vcf)
            # CSQ 헤더 필드 파싱
            csq_header_fields = []
            if 'CSQ' in pindel_vep_vcf.header.info:
                csq_info = pindel_vep_vcf.header.info['CSQ']
                if hasattr(csq_info, 'description') and csq_info.description:
                    desc = csq_info.description
                    if 'Format:' in desc:
                        format_part = desc.split('Format:')[1].strip()
                        csq_header_fields = [f.strip() for f in format_part.split('|')]
            
            # 샘플 이름 가져오기
            sample_names = list(pindel_vep_vcf.header.samples)
            sample_name = sample_names[0] if sample_names else None
            
            for record in pindel_vep_vcf:
                if str(record.chrom) != "13": continue                
                tmp_df = pd.DataFrame([{
                    'Tier': '',
                    'Oncogenecity': '',
                    'Caller': 'Pindel',
                    'Chromosome': record.chrom,
                    'Position': record.pos,                    
                    'Ref Allele': record.ref,
                    'Alt Allele': ",".join(record.alts) if record.alts else '.',                    
                    'Filters': ";".join(record.filter) if record.filter else '.',
                    'SVLEN': record.info.get('SVLEN', '.'),
                    'HGVSc': '.',
                    'HGVSp': '.',
                    'Total Depth': '.',                    
                    'Alt Depth': '.',
                    'Variant Frequency': '.',
                }])
                
                # 샘플 데이터에서 AD 추출
                if sample_name and sample_name in record.samples:
                    sample_data = record.samples[sample_name]
                    ad = sample_data.get('AD', None)
                    if ad is not None and len(ad) >= 2:
                        ref_dp = ad[0]
                        alt_dp = ad[1]
                        total_dp = ref_dp + alt_dp
                        vaf = alt_dp / total_dp if total_dp > 0 else 0.0
                        tmp_df.at[0, 'Total Depth'] = total_dp
                        tmp_df.at[0, 'Alt Depth'] = alt_dp
                        tmp_df.at[0, 'Variant Frequency'] = f"{vaf*100:.2f}"

                # svlen이 음수이거나 alt depth가 2이하라면 스킵
                if int(tmp_df.at[0, 'SVLEN']) <= 0 or int(tmp_df.at[0, 'Alt Depth']) <= 2:
                    continue

                # CSQ 파싱 (파이프로 구분된 문자열)
                if 'CSQ' in record.info and csq_header_fields:
                    tmp_df_copy = tmp_df.copy()
                    csq_values = record.info['CSQ']
                    if isinstance(csq_values, (list, tuple)):
                        csq_list = list(csq_values)
                    else:
                        csq_list = [str(csq_values)]
                    
                    for csq_value in csq_list:
                        csq_parts = csq_value.split('|')
                        csq_dict = dict(zip(csq_header_fields, csq_parts))
                        consequence = csq_dict.get('Consequence', '.')
                        transcript_id = csq_dict.get('Feature', '.')
                        if transcript_id == 'NM_004119.3':
                            tmp_df_copy.at[0, 'HGVSc'] = csq_dict.get('HGVSc', '.')
                            tmp_df_copy.at[0, 'HGVSp'] = csq_dict.get('HGVSp', '.')
                            flt3_itd_df = pd.concat([flt3_itd_df, tmp_df_copy], ignore_index=True)                                
                                                
        # 헤더 작성 (flt3_itd_df의 컬럼 이름 사용)
        for col_idx, col_name in enumerate(flt3_itd_df.columns, start=1):
            flt3_ws.cell(row=1, column=col_idx, value=col_name)
        
        # 데이터 작성
        for row_idx, (index, row) in enumerate(flt3_itd_df.iterrows(), start=2):
            for col_idx, col_name in enumerate(flt3_itd_df.columns, start=1):
                flt3_ws.cell(row=row_idx, column=col_idx, value=row[col_name])

    if 'BAF' in wb.sheetnames:
        baf_ws = wb['BAF']
        img = Image(pipeline.tp53_baf_plot_file.resolve())
        img.width = 1500
        img.height = 650
        baf_ws.add_image(img, anchor='A2')

    wb.save(pipeline.final_excel)            
    #         # 첫 번째 행에 헤더 작성 (모든 컬럼)
    #         header_row = 1
    #         for col_idx, col_name in enumerate(columns, start=1):
    #             ws.cell(row=header_row, column=col_idx, value=col_name)
            
    #         # 데이터 행 작성 (모든 컬럼을 동적으로)
    #         for row_data in data_rows:
    #             ## filter 1
    #             good_filters = [x for x in row_data['Filters'] if x in ['PASS', 'excluded_regions', 'multiallelic']]
    #             if len(good_filters) != len(row_data['Filters']):  
    #                 continue
    #             row_data['Filters'] = ', '.join(good_filters)
    #             ## filter candidate
    #             # True일때 미포함
    #             filter_flag = False
    #             for i in ['splice_region_variant', 'intron_variant', '3_prime_UTR_variant', '5_prime_UTR_variant', 'upstream_gene_variant', 'downstream_gene_variant', 'synonymous_variant']:
    #                 if i in row_data['Consequence']:
    #                     filter_flag = True                        
    #             for j in ['coding_sequence_variant', 'frameshift_variant', 'inframe_deletion', 'inframe_insertion', 'missense_variant', 'splice_acceptor_variant', 'splice_donor_variant', 'stop_gained']:
    #                 if j in row_data['Consequence']:
    #                     filter_flag = False
    #             if 'synonymous_variant' in row_data['Consequence'] and ((float(row_data['DS_AG']) if row_data['DS_AG'] != '-' else 1) >= 0.2 or (float(row_data['DS_AL']) if row_data['DS_AL'] != '-' else 1) >= 0.2 or (float(row_data['DS_DG']) if row_data['DS_DG'] != '-' else 1) >= 0.2 or (float(row_data['DS_DL']) if row_data['DS_DL'] != '-' else 1) >= 0.2):
    #                 filter_flag = False
    #             gnomad_af = row_data.get('gnomAD_4.1 AF', '-')
    #             if gnomad_af not in ('-', '') and gnomad_af:
    #                 try:
    #                     if float(gnomad_af) >= 0.001:
    #                         filter_flag = True
    #                 except (ValueError, TypeError):
    #                     pass
    #                 filter_flag = True
    #             if 'Benign' in row_data['Clinvar Germline Classfication'] or 'Likely benign' in row_data['Clinvar Germline Classfication']:
    #                 filter_flag = True
    #             if row_data['HGNC'] == 'ANKRD26' :
    #                 filter_flag = False                
    #             if 'Pathogenic' in row_data['Clinvar Germline Classfication'] or 'Likely pathogenic' in row_data['Clinvar Germline Classfication'] or 'Pathogenic' in row_data['Clinvar Oncogenicity Classfication'] or 'Likely pathogenic' in row_data['Clinvar Oncogenicity Classfication'] or 'Oncogenic' in row_data['Clinvar Oncogenicity Classfication'] or 'Likely oncogenic' in row_data['Clinvar Oncogenicity Classfication']:
    #                 filter_flag = False                

    #             for col_idx, col_name in enumerate(columns, start=1):
    #                 value = row_data.get(col_name, '')
    #                 ws.cell(row=row_count, column=col_idx, value=value)                                        
    #                 if not filter_flag:
    #                     ws_candidate.cell(row=row_count_candidate, column=col_idx, value=value)                    
    #             row_count += 1                
    #             if not filter_flag:
    #                 row_count_candidate += 1
                
            
    #         logger.info(f"Written {len(data_rows)} variants to Small_Variant_Total sheet")
    #     else:
    #         logger.warning("No variants found in Small_Variant_Total, created empty sheet")
        
    #     # FLT3_ITD 시트에 pindel과 flt3_itd_ext VCF 추가 (Excel 시트 이름과 일치)
    #     flt3_itd_data = {
    #         "pindel": {"total_variants": 0, "columns": [], "data": []},
    #         "flt3_itd_ext": {"total_variants": 0, "columns": [], "data": []}
    #     }
        
    #     if 'FLT3_ITD' in wb.sheetnames:
    #         flt3_ws = wb['FLT3_ITD']
    #         flt3_row_count = 2  # 헤더는 이미 템플릿에 있으므로 2부터 시작
            
    #         # Pindel VEP annotation 파일에서 FLT3 유전자로 annotation된 변이만 추출
    #         pindel_vep_vcf = pipeline.vep_dir / f"{sample_name}_pindel_vep.vcf"
    #         if pindel_vep_vcf.exists():
    #             logger.info(f"Reading Pindel VEP VCF: {pindel_vep_vcf}")
    #             logger.info("Filtering Pindel variants annotated with FLT3 gene")
    #             pindel_rows = _parse_vep_vcf_filter_by_gene(pindel_vep_vcf, gene_symbol="FLT3", caller_name="Pindel")
                
    #             # 헤더는 제외하고 데이터만 작성
    #             if len(pindel_rows) > 1:  # 헤더가 있는 경우
    #                 pindel_header = pindel_rows[0] if len(pindel_rows) > 0 else []
    #                 filtered_count = 0
    #                 pindel_data = []
    #                 for variant_row in pindel_rows[1:]:  # 첫 번째 행(헤더) 제외
    #                     # Excel에 작성
    #                     for col_idx, value in enumerate(variant_row, start=1):
    #                         flt3_ws.cell(row=flt3_row_count, column=col_idx, value=value)
    #                     flt3_row_count += 1
    #                     filtered_count += 1
                        
    #                     # result_data에 저장할 데이터 구성 (헤더와 매핑)
    #                     variant_dict = {}
    #                     for header_idx, header_name in enumerate(pindel_header):
    #                         if header_idx < len(variant_row):
    #                             variant_dict[header_name] = variant_row[header_idx]
    #                     pindel_data.append(variant_dict)
                    
    #                 flt3_itd_data["pindel"] = {
    #                     "total_variants": filtered_count,
    #                     "columns": pindel_header,
    #                     "data": pindel_data
    #                 }
    #                 logger.info(f"Written {filtered_count} Pindel variants annotated with FLT3 gene to FLT3_ITD sheet")
    #             else:
    #                 logger.warning(f"No Pindel variants annotated with FLT3 gene found")
    #         else:
    #             logger.warning(f"Pindel VEP VCF not found: {pindel_vep_vcf}")
            
    #         # FLT3-ITD_ext VCF 파일 찾기 및 읽기
    #         flt3_itd_dir = pipeline.variants_dir / "flt3_itd" / sample_name
    #         flt3_vcf_files = list(flt3_itd_dir.glob("*.vcf")) if flt3_itd_dir.exists() else []
            
    #         if flt3_vcf_files:
    #             flt3_vcf = flt3_vcf_files[0]  # 첫 번째 VCF 파일 사용
    #             logger.info(f"Reading FLT3-ITD VCF: {flt3_vcf}")
    #             flt3_rows = _parse_vcf_to_rows(flt3_vcf, caller_name="FLT3_ITD_ext")
                
    #             # 헤더는 제외하고 데이터만 작성
    #             if len(flt3_rows) > 1:  # 헤더가 있는 경우
    #                 flt3_header = flt3_rows[0] if len(flt3_rows) > 0 else []
    #                 flt3_data = []
    #                 for variant_row in flt3_rows[1:]:  # 첫 번째 행(헤더) 제외
    #                     # Excel에 작성
    #                     for col_idx, value in enumerate(variant_row, start=1):
    #                         flt3_ws.cell(row=flt3_row_count, column=col_idx, value=value)
    #                     flt3_row_count += 1
                        
    #                     # result_data에 저장할 데이터 구성 (헤더와 매핑)
    #                     variant_dict = {}
    #                     for header_idx, header_name in enumerate(flt3_header):
    #                         if header_idx < len(variant_row):
    #                             variant_dict[header_name] = variant_row[header_idx]
    #                     flt3_data.append(variant_dict)
                    
    #                 flt3_itd_data["flt3_itd_ext"] = {
    #                     "total_variants": len(flt3_rows) - 1,
    #                     "columns": flt3_header,
    #                     "data": flt3_data
    #                 }
    #                 logger.info(f"Written {len(flt3_rows) - 1} FLT3-ITD variants to FLT3_ITD sheet")
    #             else:
    #                 logger.warning(f"No FLT3-ITD variants found in {flt3_vcf}")
    #         else:
    #             logger.warning(f"FLT3-ITD VCF not found in: {flt3_itd_dir}")
        
    #     # result_data["FLT3_ITD"]에 저장 (Excel "FLT3_ITD" 시트와 대응)
    #     result_data["FLT3_ITD"] = flt3_itd_data
        
    #     # Summary 시트 생성
    #     summary_ws = wb.create_sheet('Summary')
    #     summary_data = [
    #         ["Sample Name", sample_name],
    #         ["Analysis Date", result_data["timestamp"]],
    #         ["VEP VCF", "✓" if vep_vcf.exists() else "✗"],
    #         ["Nirvana JSON", "✓" if nirvana_json.exists() else "✗"],
    #         ["Total Variants (Nirvana)", len(nirvana_df) if nirvana_df is not None and not nirvana_df.empty else 0],
    #         ["Total Variants (VEP)", len(vep_df) if vep_df is not None and not vep_df.empty else 0],
    #         ["Total Variants (Final)", result_data.get("Small_Variant_Total", {}).get("total_variants", 0)],
    #     ]
    #     for row_idx, (item, value) in enumerate(summary_data, start=1):
    #         summary_ws.cell(row=row_idx, column=1, value=item)
    #         summary_ws.cell(row=row_idx, column=2, value=value)
        
    #     # Excel 파일 저장
    #     wb.save(final_excel)
    #     logger.info(f"Final Excel report created: {final_excel}")
    # except Exception as e:
    #     logger.error(f"Failed to create final Excel: {e}", exc_info=True)
    
    # # 5. JSON 파일 저장
    # logger.info(f"Saving final JSON report: {final_json}")
    # try:
    #     with open(final_json, 'w', encoding='utf-8') as f:
    #         json.dump(result_data, f, indent=2, ensure_ascii=False)
    #     logger.info(f"Final JSON report saved: {final_json}")
    # except Exception as e:
    #     logger.error(f"Failed to save final JSON: {e}")
    
    # # 6. 요약 텍스트 파일 생성
    # logger.info(f"Creating summary text: {summary_txt}")
    # try:
    #     with open(summary_txt, 'w', encoding='utf-8') as f:
    #         f.write(f"Sample: {sample_name}\n")
    #         f.write(f"Date: {result_data['timestamp']}\n")
    #         f.write(f"\nInput Files:\n")
    #         for key, path in result_data['input_files'].items():
    #             exists = "✓" if path and Path(path).exists() else "✗"
    #             f.write(f"  {exists} {key}: {path}\n")
    #         f.write(f"\nOutput Files:\n")
    #         for key, path in result_data['output_files'].items():
    #             f.write(f"  {key}: {path}\n")
    #     logger.info(f"Summary text saved: {summary_txt}")
    # except Exception as e:
    #     logger.error(f"Failed to create summary text: {e}")
    
    # logger.info(f"Final results gathering completed for {sample_name}")
    
    # 최종 결과 파일을 share 디렉토리로 rsync
    files_to_sync = [pipeline.final_excel, pipeline.umi_deduped_clipov_sorted_bam, pipeline.umi_deduped_clipov_sorted_bam.with_suffix('.bai'), pipeline.tp53_baf_plot_file]  # 현재는 xlsx 파일만
    sync_final_results_to_share(
        pipeline=pipeline,
        files_to_sync=files_to_sync
    )    
    return True


def run_batch_analysis(
    pipeline,
    job_name: str,
    msg: str = None,
) -> bool:
    """
    모든 샘플의 최종 리포트를 수집하여 배치 분석 작업 수행
    Step 6에서 모든 샘플의 final report가 생성된 후 한 번만 실행
    
    Args:
        pipeline: NGSPipeline 인스턴스
        job_name: 작업 이름
        msg: 작업 설명 메시지
    
    Returns:
        bool: 성공 여부
    """        
    logger.info(f"{job_name} 시작")
    logger.info(msg)
    annotation_template_file = pipeline.reference_dir / pipeline.config['reference']['annotation_template_file']
    output_batch_excel = pipeline.base_final_dir / "batch_final_report.xlsx"
    shutil.copy2(annotation_template_file, output_batch_excel)
    wb = load_workbook(output_batch_excel)
    batch_excel_sheet_list = ['QC', 'GENE_COVERAGE', 'CDS_COVERAGE', 'ART-DECO']    
    for sheet_name in wb.sheetnames:
        if sheet_name not in batch_excel_sheet_list:
            wb.remove(wb[sheet_name])

    qc_sheet = wb['QC']
    current_row = 4
    for sample_name in pipeline.sample_names:
        sample_final_excel = pipeline.base_final_dir / sample_name /f"{sample_name}_final_report.xlsx"
        wb_sample = load_workbook(sample_final_excel)
        wb_sample_qc = wb_sample['QC']
        row_4_values = []
        for cell in wb_sample_qc[4]:
            row_4_values.append(cell.value)
        for col_idx, cell_value in enumerate(row_4_values[1:], start=2):
            qc_sheet.cell(row=current_row, column=col_idx, value=cell_value)
        wb_sample.close()
        current_row += 1
#chr	start	end	name	score	strand	gene_name	transcript_id	feature_type	exon_number

    cds_sheet = wb['CDS_COVERAGE']
    cds_coverage_rows = ['chr', 'start', 'end', 'strand', 'gene_name', 'transcript_id', 'exon_number']
    for sample_name in pipeline.sample_names:
        cds_coverage_rows.append(sample_name)
    cds_sheet.append(cds_coverage_rows)
    # 각 샘플의 exon coverage 데이터를 읽어서 mean 컬럼을 샘플 이름으로 변경하고 합치기
    exon_coverage_combined_df = None
    for sample_name in pipeline.sample_names:
        exon_coverage_file = pipeline.base_qc_dir / sample_name / f"{sample_name}_mane_exon_coverage.txt"
        exon_coverage_df = pd.read_csv(exon_coverage_file, sep='\t', 
                                       names=['chr', 'start', 'end', 'name', 'score', 'strand', 
                                              'gene_name', 'transcript_id', 'feature_type', 'exon_number', 
                                              'min', 'mean', 'max'])
        exon_coverage_df = exon_coverage_df[['chr', 'start', 'end', 'strand', 'gene_name', 'transcript_id', 'exon_number', 'mean']].rename(columns={'mean': sample_name})
        
        if exon_coverage_combined_df is None:
            exon_coverage_combined_df = exon_coverage_df
        else:
            exon_coverage_combined_df = pd.merge(exon_coverage_combined_df, exon_coverage_df, 
                                                 on=['chr', 'start', 'end', 'strand', 'gene_name', 'transcript_id', 'exon_number'], how='outer')
        
    # CDS_COVERAGE 시트에 데이터 작성
    if exon_coverage_combined_df is not None:
        for row_idx, (_, row) in enumerate(exon_coverage_combined_df.iterrows(), start=2):
            cds_sheet.cell(row=row_idx, column=1, value=row['chr'])
            cds_sheet.cell(row=row_idx, column=2, value=row['start'])
            cds_sheet.cell(row=row_idx, column=3, value=row['end'])
            cds_sheet.cell(row=row_idx, column=4, value=row['strand'])
            cds_sheet.cell(row=row_idx, column=5, value=row['gene_name'])
            cds_sheet.cell(row=row_idx, column=6, value=row['transcript_id'])
            cds_sheet.cell(row=row_idx, column=7, value=row['exon_number'])
            for col_idx, sample_name in enumerate(pipeline.sample_names, start=8):
                cds_sheet.cell(row=row_idx, column=col_idx, value=row.get(sample_name, ''))
        

    gene_coverage_sheet = wb['GENE_COVERAGE']
    gene_df = exon_coverage_combined_df.copy()
    gene_df['length'] = gene_df['end'] - gene_df['start']

    weighted_cols = []
    for sample in pipeline.sample_names:
        w_col = f'{sample}_weighted_bases'
        gene_df[w_col] = gene_df[sample] * gene_df['length']
        weighted_cols.append(w_col)

    agg_dict = {'length': 'sum'}
    for w_col in weighted_cols:
        agg_dict[w_col] = 'sum'
        
    gene_grouped = gene_df.groupby('gene_name').agg(agg_dict).reset_index()
    
    final_gene_df = pd.DataFrame()
    final_gene_df['Gene Name'] = gene_grouped['gene_name']
    
    for sample, w_col in zip(pipeline.sample_names, weighted_cols):
        final_gene_df[sample] = gene_grouped[w_col] / gene_grouped['length']

    header_row = ['Gene Name'] + pipeline.sample_names
    gene_coverage_sheet.append(header_row)
    
    for row_idx, (_, row) in enumerate(final_gene_df.iterrows(), start=2):
        gene_coverage_sheet.cell(row=row_idx, column=1, value=row['Gene Name'])
        for col_idx, sample_name in enumerate(pipeline.sample_names, start=2):
            # 소수점 2자리 정도로 반올림해서 넣으면 보기 좋음 (선택사항)
            val = row.get(sample_name, 0)
            gene_coverage_sheet.cell(row=row_idx, column=col_idx, value=round(val, 2))

    if 'ART-DECO' in wb.sheetnames:
        art_deco_sheet = wb['ART-DECO']
        if pipeline.length_of_samples < 3:
            text = "ART-DECO is not performed for less than 3 samples"
            art_deco_sheet.cell(row=1, column=1, value=text) 
        else:
            art_deco_long_report_df = pd.read_csv(pipeline.art_deco_file, sep='\t', header=0)
            # 헤더 작성 (1행에 모든 컬럼명)
            for col_idx, col_name in enumerate(art_deco_long_report_df.columns, start=1):
                art_deco_sheet.cell(row=1, column=col_idx, value=col_name)
            
            # 데이터 행 작성 (2행부터 모든 컬럼 값)
            for index, row in art_deco_long_report_df.iterrows():
                for col_idx, col_name in enumerate(art_deco_long_report_df.columns, start=1):
                    art_deco_sheet.cell(row=index+2, column=col_idx, value=row[col_name])   
            
            current_row = 1

    # 없으면 만들기
    if 'TARGET_PANEL_COVERAGE' not in wb.sheetnames:
        target_panel_sheet = wb.create_sheet('TARGET_PANEL_COVERAGE')
    else:
        target_panel_sheet = wb['TARGET_PANEL_COVERAGE']
    
    cds_coverage_rows = ['chr', 'start', 'end', 'info']
    for sample_name in pipeline.sample_names:
        cds_coverage_rows.append(sample_name)
    target_panel_sheet.append(cds_coverage_rows)
    # 각 샘플의 exon coverage 데이터를 읽어서 mean 컬럼을 샘플 이름으로 변경하고 합치기
    exon_coverage_combined_df = None
    for sample_name in pipeline.sample_names:
        exon_coverage_file = pipeline.base_qc_dir / sample_name / f"{sample_name}_target_panel_exon_coverage.txt"
        exon_coverage_df = pd.read_csv(exon_coverage_file, sep='\t', 
                                       names=['chr', 'start', 'end', 'info', 'min', 'mean', 'max'])
        exon_coverage_df = exon_coverage_df[['chr', 'start', 'end', 'info', 'mean']].rename(columns={'mean': sample_name})
        
        if exon_coverage_combined_df is None:
            exon_coverage_combined_df = exon_coverage_df
        else:
            exon_coverage_combined_df = pd.merge(exon_coverage_combined_df, exon_coverage_df, 
                                                 on=['chr', 'start', 'end', 'info'], how='outer')
        
    # CDS_COVERAGE 시트에 데이터 작성
    if exon_coverage_combined_df is not None:
        for row_idx, (_, row) in enumerate(exon_coverage_combined_df.iterrows(), start=2):
            target_panel_sheet.cell(row=row_idx, column=1, value=row['chr'])
            target_panel_sheet.cell(row=row_idx, column=2, value=row['start'])
            target_panel_sheet.cell(row=row_idx, column=3, value=row['end'])
            target_panel_sheet.cell(row=row_idx, column=4, value=row['info'])
            for col_idx, sample_name in enumerate(pipeline.sample_names, start=5):
                target_panel_sheet.cell(row=row_idx, column=col_idx, value=row.get(sample_name, ''))

    wb.save(output_batch_excel)

    # 최종 결과 파일을 share 디렉토리로 rsync
    files_to_sync = [output_batch_excel]  # 현재는 xlsx 파일만
    sync_final_results_to_share(
        pipeline=pipeline,
        files_to_sync=files_to_sync
    )    
    return True
    