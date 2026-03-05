#!/usr/bin/env python3
"""
SRA Data Download Script
Downloads sequencing data from NCBI SRA using accession IDs
"""

import argparse
import subprocess
import logging
import sys
import os
from pathlib import Path
from typing import List

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def check_sra_tools():
    """Check if sra-tools are installed"""
    try:
        subprocess.run(['fastq-dump', '--version'], 
                      capture_output=True, check=True)
        return True
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False


def download_sra_data(accession_ids: List[str], output_dir: Path, 
                      use_docker: bool = False, threads: int = 4, compress: bool = False):
    """
    Download SRA data using accession IDs
    
    Args:
        accession_ids: List of SRA accession IDs (e.g., SRR33123XX)
        output_dir: Directory to save downloaded FastQ files
        use_docker: Use Docker container for sra-tools
        threads: Number of threads for fasterq-dump
        compress: Compress FastQ files with gzip
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    # Convert to absolute path for Docker volume mounts
    output_dir_abs = output_dir.resolve()
    ncbi_cache_dir = output_dir_abs / 'ncbi_cache'
    ncbi_cache_dir.mkdir(exist_ok=True)
    
    if use_docker:
        docker_image = "ncbi/sra-tools:latest"
        logger.info(f"Using Docker image: {docker_image}")
    else:
        if not check_sra_tools():
            logger.error("fastq-dump not found. Please install sra-tools or use --use-docker flag")
            sys.exit(1)
    
    for acc_id in accession_ids:
        acc_id = acc_id.strip()
        if not acc_id:
            continue
            
        logger.info(f"Downloading {acc_id} as FastQ...")
        
        try:
            if use_docker:
                # Get current user ID and group ID to run Docker as non-root
                uid = os.getuid()
                gid = os.getgid()
                
                # Use fastq-dump --split-3 to directly download as FastQ
                fastq_cmd = [
                    'docker', 'run', '--rm',
                    '--user', f'{uid}:{gid}',
                    '-v', f'{output_dir_abs}:/data/output',
                    '-v', f'{ncbi_cache_dir}:/root/ncbi',  # SRA cache location
                    docker_image,
                    'fastq-dump',
                    '--split-3',  # Split paired-end reads, keep unpaired separate
                    '--outdir', '/data/output',
                    acc_id
                ]
                
                if compress:
                    fastq_cmd.append('--gzip')
                
                subprocess.run(fastq_cmd, check=True)
                    
            else:
                # Use fastq-dump --split-3 directly
                fastq_cmd = [
                    'fastq-dump',
                    '--split-3',
                    '--outdir', str(output_dir),
                    acc_id
                ]
                
                if compress:
                    fastq_cmd.append('--gzip')
                
                subprocess.run(fastq_cmd, check=True)
            
            # Verify FastQ files were created
            if compress:
                fastq_files = list(output_dir_abs.glob(f'{acc_id}*.fastq.gz'))
            else:
                fastq_files = list(output_dir_abs.glob(f'{acc_id}*.fastq'))
            
            if fastq_files:
                logger.info(f"FastQ files created: {[f.name for f in fastq_files]}")
                total_size = sum(f.stat().st_size for f in fastq_files) / 1024 / 1024
                logger.info(f"Total size: {total_size:.2f} MB")
            else:
                logger.warning(f"No FastQ files found for {acc_id}")
            
            logger.info(f"Successfully downloaded {acc_id}")
            
        except subprocess.CalledProcessError as e:
            logger.error(f"Error downloading {acc_id}: {e}")
            if e.stdout:
                logger.error(f"stdout: {e.stdout}")
            if e.stderr:
                logger.error(f"stderr: {e.stderr}")
            continue


def read_accession_file(file_path: Path) -> List[str]:
    """Read accession IDs from a file (one per line)"""
    accession_ids = []
    with open(file_path, 'r') as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith('#'):
                # Handle CSV format (first column)
                if ',' in line:
                    line = line.split(',')[0].strip()
                accession_ids.append(line)
    return accession_ids


def main():
    parser = argparse.ArgumentParser(
        description='Download SRA sequencing data using accession IDs'
    )
    parser.add_argument(
        '--accession-file',
        type=str,
        help='File containing accession IDs (one per line)'
    )
    parser.add_argument(
        '--accession-ids',
        type=str,
        nargs='+',
        help='Accession IDs directly (e.g., SRR331231 SRR331232)'
    )
    parser.add_argument(
        '--output-dir',
        type=str,
        default='data/ncbi',
        help='Output directory for downloaded FastQ files'
    )
    parser.add_argument(
        '--use-docker',
        action='store_true',
        help='Use Docker container for sra-tools'
    )
    parser.add_argument(
        '--threads',
        type=int,
        default=4,
        help='Number of threads (not used with fastq-dump, kept for compatibility)'
    )
    parser.add_argument(
        '--compress',
        action='store_true',
        help='Compress FastQ files with gzip (.fastq.gz)'
    )
    
    args = parser.parse_args()
    
    # Get accession IDs
    accession_ids = []
    if args.accession_file:
        accession_ids = read_accession_file(Path(args.accession_file))
        logger.info(f"Read {len(accession_ids)} accession IDs from {args.accession_file}")
    elif args.accession_ids:
        accession_ids = args.accession_ids
        logger.info(f"Using {len(accession_ids)} accession IDs from command line")
    else:
        logger.error("Please provide either --accession-file or --accession-ids")
        parser.print_help()
        sys.exit(1)
    
    if not accession_ids:
        logger.error("No accession IDs found")
        sys.exit(1)
    
    # Download data
    output_dir = Path(args.output_dir).resolve()
    download_sra_data(accession_ids, output_dir, args.use_docker, args.threads, args.compress)
    
    logger.info(f"Download complete. Files saved to: {output_dir}")


if __name__ == '__main__':
    main()
