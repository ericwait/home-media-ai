"""
Imaging utilities for HomeMedia AI.

Handles thumbnail generation and image processing for both standard
raster images (JPG, PNG) and RAW files (CR2, ARW, etc.).
"""
import logging
import rawpy
import imageio
from pathlib import Path
from PIL import Image, ImageOps
from typing import Optional, Tuple

logger = logging.getLogger(__name__)

# Standard size for thumbnails
THUMBNAIL_SIZE = (500, 500)

def generate_thumbnail(
    source_path: Path,
    target_path: Path,
    size: Tuple[int, int] = THUMBNAIL_SIZE
) -> bool:
    """
    Generate a WebP thumbnail from a source image (Raster or RAW).
    
    Args:
        source_path: Path to original image file
        target_path: Path where the thumbnail should be saved (must be .webp)
        size: Max (width, height) for the thumbnail

    Returns:
        True if successful, False otherwise.
    """
    if not source_path.exists():
        logger.error(f"Source file not found: {source_path}")
        return False
        
    # Ensure target directory exists
    target_path.parent.mkdir(parents=True, exist_ok=True)
    
    try:
        ext = source_path.suffix.lower()
        
        # 1. Try processing as standard image first (Pillow)
        if ext in ['.jpg', '.jpeg', '.png', '.webp', '.heic', '.tif', '.tiff']:
            return _process_raster(source_path, target_path, size)
            
        # 2. Try processing as RAW
        # Common raw extensions
        raw_exts = ['.cr2', '.cr3', '.nef', '.arw', '.dng', '.raf', '.orf', '.rw2']
        if ext in raw_exts:
            return _process_raw(source_path, target_path, size)
            
        logger.warning(f"Unsupported format for thumbnail: {ext}")
        return False
        
    except Exception as e:
        logger.error(f"Failed to generate thumbnail for {source_path}: {e}")
        return False

def _process_raster(source: Path, target: Path, size: Tuple[int, int]) -> bool:
    """Generate thumbnail using Pillow for standard images."""
    try:
        with Image.open(source) as img:
            # Correct orientation from EXIF
            img = ImageOps.exif_transpose(img)

            # Convert to RGB (handle RGBA or CMYK)
            if img.mode in ('P', 'CMYK'):
                img = img.convert('RGB')
            # Keep RGBA for WebP transparency if present, otherwise RGB
            
            img.thumbnail(size, Image.Resampling.LANCZOS)
            img.save(target, "WEBP", quality=80, method=4)
            return True
    except Exception as e:
        logger.error(f"Pillow processing failed for {source}: {e}")
        return False

def _process_raw(source: Path, target: Path, size: Tuple[int, int]) -> bool:
    """Generate thumbnail using rawpy for RAW images."""
    try:
        with rawpy.imread(str(source)) as raw:
            # Extract embedded thumbnail if possible (faster)
            try:
                thumb = raw.extract_thumb()
                if thumb.format == rawpy.ThumbFormat.JPEG:
                    # Save embedded JPEG to bytes, then open with Pillow to resize
                    import io
                    with Image.open(io.BytesIO(thumb.data)) as img:
                        # Correct orientation from EXIF (embedded thumbnails often have it)
                        img = ImageOps.exif_transpose(img)
                        
                        img.thumbnail(size, Image.Resampling.LANCZOS)
                        img.save(target, "WEBP", quality=80, method=4)
                        return True
            except Exception as e:
                logger.debug(f"Could not extract embedded thumbnail: {e}. Falling back to full demosaic.")

            # Full demosaic (slower but guaranteed)
            rgb = raw.postprocess(use_camera_wb=True)
            # imageio to PIL
            img = Image.fromarray(rgb)
            # Note: Full demosaic usually loses EXIF, so rotation might still be wrong here
            # without extra logic. But embedded thumb (99% of cases) is fixed above.
            img.thumbnail(size, Image.Resampling.LANCZOS)
            img.save(target, "WEBP", quality=80, method=4)
            return True
            
    except Exception as e:
        logger.error(f"RAW processing failed for {source}: {e}")
        return False
