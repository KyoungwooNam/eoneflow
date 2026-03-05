"""
VCF 정확도 측정 스크립트

두 개의 VCF.gz 파일(Ground truth와 Predicted)과 BED 파일을 받아서
타겟 영역 내에서 변이 호출 정확도를 측정합니다.

작성자: Auto-generated
날짜: 2026-01-28
"""

import argparse
import logging
from pathlib import Path
from typing import Dict, Set, Tuple, List
import pandas as pd
import pysam

# 로깅 설정
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def load_bed_regions(bed_file: Path) -> Set[Tuple[str, int, int]]:
    """
    BED 파일에서 타겟 영역을 로드합니다.
    
    Args:
        bed_file: BED 파일 경로
    
    Returns:
        Set[Tuple[str, int, int]]: (chromosome, start, end) 튜플의 집합
    """
    logger.info(f"BED 파일 로드: {bed_file}")
    regions = set()
    
    with open(bed_file, 'r') as f:
        for line in f:
            if line.startswith('#'):
                continue
            fields = line.strip().split('\t')
            if len(fields) < 3:
                continue
            
            chrom = fields[0].replace('chr', '').replace('Chr', '').replace('CHR', '')
            start = int(fields[1])
            end = int(fields[2])
            
            # BED 파일은 0-based, half-open이므로 end는 포함하지 않음
            # 하지만 VCF 비교를 위해 end-1까지 포함하는 것으로 처리
            regions.add((chrom, start, end))
    
    logger.info(f"BED 파일에서 {len(regions)}개 영역 로드")
    return regions


def is_in_bed_region(chrom: str, pos: int, bed_regions: Set[Tuple[str, int, int]]) -> bool:
    """
    변이가 BED 영역 내에 있는지 확인합니다.
    
    Args:
        chrom: 염색체 이름
        pos: 위치
        bed_regions: BED 영역 집합
    
    Returns:
        bool: 영역 내에 있으면 True
    """
    chrom_clean = str(chrom).replace('chr', '').replace('Chr', '').replace('CHR', '')
    
    for bed_chrom, bed_start, bed_end in bed_regions:
        if bed_chrom == chrom_clean and bed_start <= pos < bed_end:
            return True
    return False


def normalize_variant(chrom: str, pos: int, ref: str, alt: str) -> str:
    """
    변이를 정규화하여 비교 가능한 형태로 변환합니다.
    
    Args:
        chrom: 염색체 이름
        pos: 위치
        ref: Reference allele
        alt: Alternate allele
    
    Returns:
        str: 정규화된 변이 ID (chrom:pos:ref:alt)
    """
    chrom_clean = str(chrom).replace('chr', '').replace('Chr', '').replace('CHR', '')
    return f"{chrom_clean}:{pos}:{ref}:{alt}"


def extract_vaf_from_sample(record, sample_name=None, use_mutect2_ad=False):
    """
    VCF record에서 VAF를 추출합니다.
    
    Args:
        record: pysam VariantRecord
        sample_name: 샘플 이름 (None이면 첫 번째 샘플 사용)
        use_mutect2_ad: True이면 MUTECT_AD 또는 DEEPSOMATIC_AD 필드를 우선적으로 사용 (predicted VCF용)
    
    Returns:
        float: VAF 값 (없으면 None)
    """
    try:
        if len(record.samples) == 0:
            return None
        
        # 샘플 이름이 지정되지 않으면 첫 번째 샘플 사용
        if sample_name is None:
            sample_name = list(record.samples.keys())[0]
        
        if sample_name not in record.samples:
            return None
        
        sample = record.samples[sample_name]
        
        # Predicted VCF인 경우 샘플별 특정 필드 우선 사용
        if use_mutect2_ad:
            # DEEPSOMATIC 샘플: VAF 필드 직접 사용 (이미 계산된 값)
            if sample_name == 'DEEPSOMATIC' and 'VAF' in sample:
                vaf = sample['VAF']
                if isinstance(vaf, (list, tuple)) and len(vaf) > 0:
                    vaf_val = vaf[0] if isinstance(vaf, (list, tuple)) else vaf
                    if isinstance(vaf_val, (int, float)) and vaf_val >= 0:
                        return float(vaf_val)
                elif isinstance(vaf, (int, float)) and vaf >= 0:
                    return float(vaf)
            
            # DEEPSOMATIC 샘플: DEEPSOMATIC_AD로 계산
            if sample_name == 'DEEPSOMATIC' and 'DEEPSOMATIC_AD' in sample:
                deepsomatic_ad = sample['DEEPSOMATIC_AD']
                if isinstance(deepsomatic_ad, (list, tuple)) and len(deepsomatic_ad) >= 2:
                    ref_dp = deepsomatic_ad[0]
                    alt_dp = deepsomatic_ad[1]
                    total_dp = ref_dp + alt_dp
                    if total_dp > 0:
                        return alt_dp / total_dp
            
            # MUTECT2 샘플: MUTECT_AD 사용 (MUTECT2_AD가 아님)
            if sample_name == 'MUTECT2' and 'MUTECT_AD' in sample:
                mutect_ad = sample['MUTECT_AD']
                if isinstance(mutect_ad, (list, tuple)) and len(mutect_ad) >= 2:
                    ref_dp = mutect_ad[0]
                    alt_dp = mutect_ad[1]
                    total_dp = ref_dp + alt_dp
                    if total_dp > 0:
                        return alt_dp / total_dp
            
            # VARSCAN2 샘플: VARSCAN_RD와 VARSCAN_AD 사용
            if sample_name == 'VARSCAN2':
                if 'VARSCAN_RD' in sample and 'VARSCAN_AD' in sample:
                    varscan_rd = sample['VARSCAN_RD']
                    varscan_ad = sample['VARSCAN_AD']
                    if isinstance(varscan_ad, (list, tuple)) and len(varscan_ad) > 0:
                        ref_dp = varscan_rd if isinstance(varscan_rd, (int, float)) else varscan_rd[0] if isinstance(varscan_rd, (list, tuple)) else 0
                        alt_dp = varscan_ad[0] if isinstance(varscan_ad, (list, tuple)) else varscan_ad
                        total_dp = ref_dp + alt_dp
                        if total_dp > 0:
                            return alt_dp / total_dp
        
        # 일반적인 AD (Allele Depth) 필드 확인
        if 'AD' in sample:
            ad = sample['AD']
            if isinstance(ad, (list, tuple)) and len(ad) >= 2:
                ref_dp = ad[0]
                alt_dp = ad[1]
                total_dp = ref_dp + alt_dp
                if total_dp > 0:
                    return alt_dp / total_dp
        
        # VAF 필드 직접 확인 (일부 caller가 이미 계산된 VAF 제공)
        if 'VAF' in sample:
            vaf = sample['VAF']
            if isinstance(vaf, (list, tuple)) and len(vaf) > 0:
                vaf_val = vaf[0] if isinstance(vaf, (list, tuple)) else vaf
                if isinstance(vaf_val, (int, float)) and vaf_val >= 0:
                    return float(vaf_val)
            elif isinstance(vaf, (int, float)) and vaf >= 0:
                return float(vaf)
        
        # AO (Alternate Allele Observations)와 RO (Reference Allele Observations) 확인
        if 'AO' in sample and 'RO' in sample:
            ao = sample['AO']
            ro = sample['RO']
            if isinstance(ao, (list, tuple)) and len(ao) > 0:
                ao_val = ao[0] if isinstance(ao, (list, tuple)) else ao
                ro_val = ro if isinstance(ro, (int, float)) else ro[0] if isinstance(ro, (list, tuple)) else 0
                total = ao_val + ro_val
                if total > 0:
                    return ao_val / total
        
        # DP와 AD 조합 확인
        if 'DP' in sample and 'AD' in sample:
            dp = sample['DP']
            ad = sample['AD']
            if isinstance(ad, (list, tuple)) and len(ad) >= 2:
                alt_dp = ad[1]
                if dp > 0:
                    return alt_dp / dp
        
    except Exception as e:
        logger.debug(f"VAF 추출 실패: {e}")
        return None
    
    return None


def load_vcf_variants_with_info(
    vcf_file: Path, 
    bed_regions: Set[Tuple[str, int, int]],
    use_mutect2_ad: bool = False
) -> Dict[str, Dict]:
    """
    VCF 파일에서 변이를 로드하고 상세 정보를 포함합니다.
    
    Args:
        vcf_file: VCF 파일 경로 (.vcf.gz)
        bed_regions: BED 영역 집합
        use_mutect2_ad: True이면 MUTECT2_AD 필드를 우선적으로 사용 (predicted VCF용)
    
    Returns:
        Dict[str, Dict]: 변이 ID를 키로 하고 변이 정보를 값으로 하는 딕셔너리
                        각 변이 정보: {chrom, pos, ref, alt, vaf, qual, filter, info}
    """
    logger.info(f"VCF 파일 로드 (상세 정보 포함): {vcf_file}")
    if use_mutect2_ad:
        logger.info("MUTECT2_AD 필드를 우선적으로 사용하여 VAF 계산")
    variants = {}
    
    try:
        vcf = pysam.VariantFile(str(vcf_file), index_filename=None)
        
        # VCF 헤더에서 FORMAT 필드 순서 가져오기 (predicted VCF인 경우)
        format_field_order = []
        if use_mutect2_ad and vcf.header.samples:
            # 첫 번째 샘플의 FORMAT 필드 순서 확인
            # 실제로는 VCF 헤더의 FORMAT 라인 순서를 따라야 하지만,
            # 샘플에서 필드를 가져올 때 순서를 보장하기 위해 헤더 확인
            # pysam에서는 샘플 필드 순서가 헤더 순서와 일치함
            pass  # 샘플에서 직접 가져올 때 순서 보장됨
        
        for record in vcf:
            chrom = record.chrom
            pos = record.pos
            ref = record.ref
            alts = record.alts if record.alts else []
            
            # BED 영역 내에 있는지 확인
            if not is_in_bed_region(chrom, pos, bed_regions):
                continue
            
            # 각 ALT allele에 대해 변이 생성
            for alt in alts:
                variant_id = normalize_variant(chrom, pos, ref, alt)
                
                # VAF 추출 (use_mutect2_ad 플래그 전달)
                vaf = extract_vaf_from_sample(record, use_mutect2_ad=use_mutect2_ad)
                
                # 샘플 정보 저장 (predicted VCF인 경우 ref, alt, freq 계산)
                sample_data = {}
                if use_mutect2_ad and record.samples:
                    for sample_name in record.samples.keys():
                        sample = record.samples[sample_name]
                        # final.py 참고: 각 샘플별로 ref, alt, freq 계산 (별도 컬럼으로 저장)
                        sample_data[sample_name] = {
                            'ref': '.',
                            'alt': '.',
                            'freq': '.'
                        }
                        
                        if sample_name == 'MUTECT2':
                            mutect_ad = sample.get('MUTECT_AD', None)
                            if mutect_ad is not None and isinstance(mutect_ad, (list, tuple)) and len(mutect_ad) >= 2:
                                ref = mutect_ad[0]
                                alt = mutect_ad[1]
                                sample_data[sample_name]['ref'] = str(ref)
                                sample_data[sample_name]['alt'] = str(alt)
                                if (ref + alt) > 0:
                                    freq = f"{alt / (ref + alt):.4f}"
                                    sample_data[sample_name]['freq'] = freq
                        
                        elif sample_name == 'VARSCAN2':
                            varscan_rd = sample.get('VARSCAN_RD', None)
                            varscan_ad = sample.get('VARSCAN_AD', None)
                            if varscan_rd is not None and varscan_ad is not None:
                                if isinstance(varscan_ad, (list, tuple)) and len(varscan_ad) > 0:
                                    ref = varscan_rd if isinstance(varscan_rd, (int, float)) else varscan_rd[0] if isinstance(varscan_rd, (list, tuple)) else 0
                                    alt = varscan_ad[0]
                                    sample_data[sample_name]['ref'] = str(ref)
                                    sample_data[sample_name]['alt'] = str(alt)
                                    if (ref + alt) > 0:
                                        freq = f"{alt / (ref + alt):.4f}"
                                        sample_data[sample_name]['freq'] = freq
                        
                        elif sample_name == 'STRELKA2':
                            strelka_ad = sample.get('STRELKA_AD', None)
                            if strelka_ad is not None and isinstance(strelka_ad, (list, tuple)) and len(strelka_ad) >= 2:
                                ref = strelka_ad[0]
                                alt = strelka_ad[1]
                                sample_data[sample_name]['ref'] = str(ref)
                                sample_data[sample_name]['alt'] = str(alt)
                                if (ref + alt) > 0:
                                    freq = f"{alt / (ref + alt):.4f}"
                                    sample_data[sample_name]['freq'] = freq
                        
                        elif sample_name == 'DEEPSOMATIC':
                            deepsomatic_ad = sample.get('DEEPSOMATIC_AD', None)
                            if deepsomatic_ad is not None and isinstance(deepsomatic_ad, (list, tuple)) and len(deepsomatic_ad) >= 2:
                                ref = deepsomatic_ad[0]
                                alt = deepsomatic_ad[1]
                                sample_data[sample_name]['ref'] = str(ref)
                                sample_data[sample_name]['alt'] = str(alt)
                                if (ref + alt) > 0:
                                    freq = f"{alt / (ref + alt):.4f}"
                                    sample_data[sample_name]['freq'] = freq
                
                # 변이 정보 저장
                variants[variant_id] = {
                    'chrom': str(chrom).replace('chr', '').replace('Chr', '').replace('CHR', ''),
                    'pos': pos,
                    'ref': ref,
                    'alt': alt,
                    'vaf': vaf if vaf is not None else '.',
                    'qual': record.qual if record.qual is not None else '.',
                    'filter': ';'.join(record.filter.keys()) if record.filter else 'PASS',
                    'info': dict(record.info) if record.info else {},
                    'sample_data': sample_data  # 샘플 데이터 추가
                }
        
        vcf.close()
        logger.info(f"VCF 파일에서 {len(variants)}개 변이 로드 (BED 필터링 후)")
        
    except Exception as e:
        logger.error(f"VCF 파일 로드 실패: {e}", exc_info=True)
        raise
    
    return variants


def load_vcf_variants(vcf_file: Path, bed_regions: Set[Tuple[str, int, int]]) -> Set[str]:
    """
    VCF 파일에서 변이를 로드하고 BED 영역으로 필터링합니다.
    (하위 호환성을 위한 함수)
    
    Args:
        vcf_file: VCF 파일 경로 (.vcf.gz)
        bed_regions: BED 영역 집합
    
    Returns:
        Set[str]: 정규화된 변이 ID 집합
    """
    variants_dict = load_vcf_variants_with_info(vcf_file, bed_regions)
    return set(variants_dict.keys())


def write_variant_details(
    output_file: Path,
    tp_variants: List[Dict],
    fp_variants: List[Dict],
    fn_variants: List[Dict],
    ground_truth_file: Path,
    predicted_file: Path
):
    """
    변이 상세 정보를 텍스트 파일로 저장합니다.
    
    Args:
        output_file: 출력 파일 경로
        tp_variants: True Positive 변이 리스트
        fp_variants: False Positive 변이 리스트
        fn_variants: False Negative 변이 리스트
        ground_truth_file: Ground truth VCF 파일 경로
        predicted_file: Predicted VCF 파일 경로
    """
    logger.info(f"변이 상세 정보 저장: {output_file}")
    
    with open(output_file, 'w', encoding='utf-8') as f:
        f.write("VCF 정확도 측정 - 변이 상세 정보\n")
        f.write("=" * 80 + "\n")
        f.write(f"Ground truth VCF: {ground_truth_file}\n")
        f.write(f"Predicted VCF: {predicted_file}\n")
        f.write("\n")
        
        # True Positive 변이
        f.write(f"True Positive (TP) 변이: {len(tp_variants)}개\n")
        f.write("-" * 80 + "\n")
        # 헤더 생성 (GT 정보 + PRED 샘플들)
        if tp_variants:
            pred_info = tp_variants[0].get('predicted', {})
            sample_data = pred_info.get('sample_data', {})
            sample_names = sorted(sample_data.keys())
            if sample_names:
                header = "CHROM\tPOS\tREF\tALT\tGT_VAF\tGT_QUAL\tGT_FILTER"
                for sample_name in sample_names:
                    header += f"\t{sample_name}_REF\t{sample_name}_ALT\t{sample_name}_FREQ"
                f.write(header + "\n")
                
                for var in sorted(tp_variants, key=lambda x: (x['chrom'], x['pos'])):
                    gt_info = var.get('ground_truth', {})
                    pred_info = var.get('predicted', {})
                    f.write(f"{var['chrom']}\t{var['pos']}\t{var['ref']}\t{var['alt']}\t")
                    f.write(f"{gt_info.get('vaf', '.')}\t{gt_info.get('qual', '.')}\t{gt_info.get('filter', '.')}\t")
                    
                    # 모든 샘플의 ref, alt, freq 출력
                    sample_data = pred_info.get('sample_data', {})
                    for sample_name in sample_names:
                        sample_info = sample_data.get(sample_name, {})
                        if isinstance(sample_info, dict):
                            f.write(f"{sample_info.get('ref', '.')}\t{sample_info.get('alt', '.')}\t{sample_info.get('freq', '.')}\t")
                        else:
                            # 하위 호환성: 문자열인 경우 (구버전)
                            f.write(".\t.\t.\t")
                    f.write("\n")
            else:
                # 샘플 데이터가 없는 경우 기존 형식
                f.write("CHROM\tPOS\tREF\tALT\tGT_VAF\tGT_QUAL\tGT_FILTER\tPRED_VAF\tPRED_QUAL\tPRED_FILTER\n")
                for var in sorted(tp_variants, key=lambda x: (x['chrom'], x['pos'])):
                    gt_info = var.get('ground_truth', {})
                    pred_info = var.get('predicted', {})
                    f.write(f"{var['chrom']}\t{var['pos']}\t{var['ref']}\t{var['alt']}\t")
                    f.write(f"{gt_info.get('vaf', '.')}\t{gt_info.get('qual', '.')}\t{gt_info.get('filter', '.')}\t")
                    f.write(f"{pred_info.get('vaf', '.')}\t{pred_info.get('qual', '.')}\t{pred_info.get('filter', '.')}\n")
        f.write("\n")
        
        # False Positive 변이
        f.write(f"False Positive (FP) 변이: {len(fp_variants)}개\n")
        f.write("-" * 80 + "\n")
        # 헤더 생성 (PRED 샘플들)
        if fp_variants:
            pred_info = fp_variants[0].get('predicted', {})
            sample_data = pred_info.get('sample_data', {})
            sample_names = sorted(sample_data.keys())
            if sample_names:
                header = "CHROM\tPOS\tREF\tALT"
                for sample_name in sample_names:
                    header += f"\t{sample_name}_REF\t{sample_name}_ALT\t{sample_name}_FREQ"
                f.write(header + "\n")
                
                for var in sorted(fp_variants, key=lambda x: (x['chrom'], x['pos'])):
                    pred_info = var.get('predicted', {})
                    f.write(f"{var['chrom']}\t{var['pos']}\t{var['ref']}\t{var['alt']}\t")
                    
                    # 모든 샘플의 ref, alt, freq 출력
                    sample_data = pred_info.get('sample_data', {})
                    for sample_name in sample_names:
                        sample_info = sample_data.get(sample_name, {})
                        if isinstance(sample_info, dict):
                            f.write(f"{sample_info.get('ref', '.')}\t{sample_info.get('alt', '.')}\t{sample_info.get('freq', '.')}\t")
                        else:
                            # 하위 호환성: 문자열인 경우 (구버전)
                            f.write(".\t.\t.\t")
                    f.write("\n")
            else:
                # 샘플 데이터가 없는 경우 기존 형식
                f.write("CHROM\tPOS\tREF\tALT\tPRED_VAF\tPRED_QUAL\tPRED_FILTER\n")
                for var in sorted(fp_variants, key=lambda x: (x['chrom'], x['pos'])):
                    pred_info = var.get('predicted', {})
                    f.write(f"{var['chrom']}\t{var['pos']}\t{var['ref']}\t{var['alt']}\t")
                    f.write(f"{pred_info.get('vaf', '.')}\t{pred_info.get('qual', '.')}\t{pred_info.get('filter', '.')}\n")
        f.write("\n")
        
        # False Negative 변이
        f.write(f"False Negative (FN) 변이: {len(fn_variants)}개\n")
        f.write("-" * 80 + "\n")
        f.write("CHROM\tPOS\tREF\tALT\tGT_VAF\tGT_QUAL\tGT_FILTER\n")
        for var in sorted(fn_variants, key=lambda x: (x['chrom'], x['pos'])):
            gt_info = var.get('ground_truth', {})
            f.write(f"{var['chrom']}\t{var['pos']}\t{var['ref']}\t{var['alt']}\t")
            f.write(f"{gt_info.get('vaf', '.')}\t{gt_info.get('qual', '.')}\t{gt_info.get('filter', '.')}\n")
        f.write("\n")
    
    logger.info(f"변이 상세 정보 저장 완료: {output_file}")


def calculate_metrics(
    ground_truth_variants: Set[str],
    predicted_variants: Set[str]
) -> Dict[str, float]:
    """
    정확도 지표를 계산합니다.
    
    Args:
        ground_truth_variants: Ground truth 변이 집합
        predicted_variants: Predicted 변이 집합
    
    Returns:
        Dict[str, float]: 정확도 지표 딕셔너리
    """
    # True Positive: 둘 다에서 발견된 변이
    tp = len(ground_truth_variants & predicted_variants)
    
    # False Positive: Predicted에서만 발견된 변이
    fp = len(predicted_variants - ground_truth_variants)
    
    # False Negative: Ground truth에서만 발견된 변이
    fn = len(ground_truth_variants - predicted_variants)
    
    # True Negative: 둘 다에서 발견되지 않은 변이 (계산 불가능하므로 생략)
    
    # 지표 계산
    metrics = {
        'True_Positive': tp,
        'False_Positive': fp,
        'False_Negative': fn,
        'Total_Ground_Truth': len(ground_truth_variants),
        'Total_Predicted': len(predicted_variants),
    }
    
    # Sensitivity (Recall) = TP / (TP + FN)
    if tp + fn > 0:
        metrics['Sensitivity_Recall'] = tp / (tp + fn)
    else:
        metrics['Sensitivity_Recall'] = 0.0
    
    # Precision = TP / (TP + FP)
    if tp + fp > 0:
        metrics['Precision'] = tp / (tp + fp)
    else:
        metrics['Precision'] = 0.0
    
    # F1-score = 2 * (Precision * Recall) / (Precision + Recall)
    precision = metrics['Precision']
    recall = metrics['Sensitivity_Recall']
    if precision + recall > 0:
        metrics['F1_Score'] = 2 * (precision * recall) / (precision + recall)
    else:
        metrics['F1_Score'] = 0.0
    
    return metrics


def main():
    """메인 함수"""
    parser = argparse.ArgumentParser(
        description='VCF 정확도 측정 스크립트',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
예제:
  python3 calculate_vcf_accuracy.py \\
    --ground-truth data/ground_truth.vcf.gz \\
    --predicted data/predicted.vcf.gz \\
    --bed reference/target_genes.bed \\
    --output accuracy_report.txt
        """
    )
    
    parser.add_argument(
        '--ground-truth',
        type=str,
        required=True,
        help='Ground truth VCF 파일 경로 (.vcf.gz)'
    )
    
    parser.add_argument(
        '--predicted',
        type=str,
        required=True,
        help='Predicted VCF 파일 경로 (.vcf.gz)'
    )
    
    parser.add_argument(
        '--bed',
        type=str,
        required=True,
        help='BED 파일 경로 (타겟 영역)'
    )
    
    parser.add_argument(
        '--output',
        type=str,
        default='vcf_accuracy_report.txt',
        help='출력 파일 경로 (기본값: vcf_accuracy_report.txt)'
    )
    
    parser.add_argument(
        '--variant-details',
        type=str,
        default='vcf_variant_details.txt',
        help='변이 상세 정보 출력 파일 경로 (기본값: vcf_variant_details.txt)'
    )
    
    args = parser.parse_args()
    
    # 파일 경로 검증
    ground_truth_file = Path(args.ground_truth)
    predicted_file = Path(args.predicted)
    bed_file = Path(args.bed)
    output_file = Path(args.output)
    variant_details_file = Path(args.variant_details)
    
    if not ground_truth_file.exists():
        logger.error(f"Ground truth VCF 파일이 존재하지 않습니다: {ground_truth_file}")
        return 1
    
    if not predicted_file.exists():
        logger.error(f"Predicted VCF 파일이 존재하지 않습니다: {predicted_file}")
        return 1
    
    if not bed_file.exists():
        logger.error(f"BED 파일이 존재하지 않습니다: {bed_file}")
        return 1
    
    logger.info("=" * 60)
    logger.info("VCF 정확도 측정 시작")
    logger.info("=" * 60)
    logger.info(f"Ground truth VCF: {ground_truth_file}")
    logger.info(f"Predicted VCF: {predicted_file}")
    logger.info(f"BED 파일: {bed_file}")
    logger.info(f"출력 파일: {output_file}")
    logger.info("")
    
    # BED 영역 로드
    bed_regions = load_bed_regions(bed_file)
    
    # VCF 파일에서 변이 로드 (상세 정보 포함)
    logger.info("Ground truth VCF 로드 중...")
    ground_truth_variants_dict = load_vcf_variants_with_info(ground_truth_file, bed_regions)
    ground_truth_variants = set(ground_truth_variants_dict.keys())
    
    logger.info("Predicted VCF 로드 중...")
    predicted_variants_dict = load_vcf_variants_with_info(predicted_file, bed_regions, use_mutect2_ad=True)
    predicted_variants = set(predicted_variants_dict.keys())
    
    # 정확도 지표 계산
    logger.info("정확도 지표 계산 중...")
    metrics = calculate_metrics(ground_truth_variants, predicted_variants)
    
    # TP, FP, FN 변이 분류 및 상세 정보 수집
    logger.info("변이 분류 및 상세 정보 수집 중...")
    tp_variants = []
    fp_variants = []
    fn_variants = []
    
    # True Positive: 둘 다에서 발견된 변이
    for variant_id in ground_truth_variants & predicted_variants:
        gt_info = ground_truth_variants_dict[variant_id]
        pred_info = predicted_variants_dict[variant_id]
        tp_variants.append({
            'chrom': gt_info['chrom'],
            'pos': gt_info['pos'],
            'ref': gt_info['ref'],
            'alt': gt_info['alt'],
            'ground_truth': gt_info,
            'predicted': pred_info
        })
    
    # False Positive: Predicted에서만 발견된 변이
    for variant_id in predicted_variants - ground_truth_variants:
        pred_info = predicted_variants_dict[variant_id]
        fp_variants.append({
            'chrom': pred_info['chrom'],
            'pos': pred_info['pos'],
            'ref': pred_info['ref'],
            'alt': pred_info['alt'],
            'predicted': pred_info
        })
    
    # False Negative: Ground truth에서만 발견된 변이
    for variant_id in ground_truth_variants - predicted_variants:
        gt_info = ground_truth_variants_dict[variant_id]
        fn_variants.append({
            'chrom': gt_info['chrom'],
            'pos': gt_info['pos'],
            'ref': gt_info['ref'],
            'alt': gt_info['alt'],
            'ground_truth': gt_info
        })
    
    # 변이 상세 정보 파일 저장
    write_variant_details(
        variant_details_file,
        tp_variants,
        fp_variants,
        fn_variants,
        ground_truth_file,
        predicted_file
    )
    
    # 결과 출력
    logger.info("")
    logger.info("=" * 60)
    logger.info("정확도 측정 결과")
    logger.info("=" * 60)
    logger.info(f"True Positive (TP): {metrics['True_Positive']}")
    logger.info(f"False Positive (FP): {metrics['False_Positive']}")
    logger.info(f"False Negative (FN): {metrics['False_Negative']}")
    logger.info(f"Total Ground Truth Variants: {metrics['Total_Ground_Truth']}")
    logger.info(f"Total Predicted Variants: {metrics['Total_Predicted']}")
    logger.info("")
    logger.info(f"Sensitivity (Recall): {metrics['Sensitivity_Recall']:.4f} ({metrics['Sensitivity_Recall']*100:.2f}%)")
    logger.info(f"Precision: {metrics['Precision']:.4f} ({metrics['Precision']*100:.2f}%)")
    logger.info(f"F1-Score: {metrics['F1_Score']:.4f}")
    logger.info("")
    
    # 결과를 파일로 저장
    with open(output_file, 'w') as f:
        f.write("VCF 정확도 측정 결과\n")
        f.write("=" * 60 + "\n")
        f.write(f"Ground truth VCF: {ground_truth_file}\n")
        f.write(f"Predicted VCF: {predicted_file}\n")
        f.write(f"BED 파일: {bed_file}\n")
        f.write("\n")
        f.write("정확도 지표:\n")
        f.write("-" * 60 + "\n")
        f.write(f"True Positive (TP): {metrics['True_Positive']}\n")
        f.write(f"False Positive (FP): {metrics['False_Positive']}\n")
        f.write(f"False Negative (FN): {metrics['False_Negative']}\n")
        f.write(f"Total Ground Truth Variants: {metrics['Total_Ground_Truth']}\n")
        f.write(f"Total Predicted Variants: {metrics['Total_Predicted']}\n")
        f.write("\n")
        f.write(f"Sensitivity (Recall): {metrics['Sensitivity_Recall']:.4f} ({metrics['Sensitivity_Recall']*100:.2f}%)\n")
        f.write(f"Precision: {metrics['Precision']:.4f} ({metrics['Precision']*100:.2f}%)\n")
        f.write(f"F1-Score: {metrics['F1_Score']:.4f}\n")
        f.write("\n")
        f.write("=" * 60 + "\n")
        f.write("\n")
        f.write("설명:\n")
        f.write("- Sensitivity (Recall): Ground truth 변이 중 올바르게 예측된 비율\n")
        f.write("- Precision: 예측된 변이 중 실제로 존재하는 비율\n")
        f.write("- F1-Score: Precision과 Recall의 조화 평균\n")
    
    logger.info(f"결과가 저장되었습니다: {output_file}")
    logger.info(f"변이 상세 정보가 저장되었습니다: {variant_details_file}")
    
    return 0


if __name__ == '__main__':
    exit(main())
