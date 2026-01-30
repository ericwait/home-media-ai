from fastapi import FastAPI, Depends, HTTPException, Query, Body
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker, selectinload
from sqlalchemy import select, func
from typing import List, Optional
import logging
import os
from pathlib import Path
from pydantic import BaseModel

from home_media.config import load_config, get_db_config, get_photos_root, get_thumbnails_root
from home_media.db.models import ImageModel, ImageFileModel, FileRole
from home_media.scanner.directory import _collect_files
from home_media.scanner.grouper import group_files_to_images
from home_media.imaging import generate_thumbnail

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("home_media_api")

app = FastAPI(title="Home Media AI API")

# CORS Middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Adjust for production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Database Setup
config = load_config()
db_config = get_db_config(config)

# Default to dev database for now
db_name = db_config.get('name_dev', 'home_media_dev')
user = db_config['user']
password = db_config['password']
host = db_config['host']
port = db_config['port']

DATABASE_URL = f"postgresql+asyncpg://{user}:{password}@{host}:{port}/{db_name}"

engine = create_async_engine(DATABASE_URL, echo=False)
AsyncSessionLocal = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

# Dependency to get DB session
async def get_db():
    async with AsyncSessionLocal() as session:
        yield session

@app.get("/")
async def root():
    return {"message": "Home Media AI API is running"}

class DeleteFilesRequest(BaseModel):
    file_paths: List[str]

@app.get("/admin/orphans")
async def scan_orphans():
    """
    Scan the photos directory for orphaned groups (e.g. sidecars without images).
    This performs a real-time disk scan.
    """
    try:
        photos_root = get_photos_root(config)
        files = _collect_files(photos_root, recursive=True, include_sidecars=True)
        images = group_files_to_images(files, photos_root)

        orphans = []
        for img in images:
            has_viewable = any(f.format.is_image for f in img.files)
            if not has_viewable:
                orphans.append({
                    "base_name": img.base_name,
                    "subdirectory": img.subdirectory,
                    "files": [str(f.file_path) for f in img.files]
                })
        return {"orphans": orphans, "count": len(orphans)}
    except Exception as e:
        logger.error(f"Error scanning for orphans: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/admin/orphans/delete")
async def delete_orphans(request: DeleteFilesRequest):
    """
    Delete specific files from disk.
    CAUTION: This is a destructive operation.
    """
    deleted = []
    errors = []
    
    for path_str in request.file_paths:
        try:
            p = Path(path_str)
            if p.exists() and p.is_file():
                os.remove(p)
                deleted.append(path_str)
            else:
                errors.append(f"File not found: {path_str}")
        except Exception as e:
            errors.append(f"Error deleting {path_str}: {e}")
            
    return {"deleted": deleted, "errors": errors}

@app.get("/images/{image_id}/thumbnail")
async def get_thumbnail(
    image_id: int,
    db: AsyncSession = Depends(get_db)
):
    """
    Get (or generate) a thumbnail for the image.
    """
    # 1. Check if thumbnail already exists on disk
    thumbs_root = get_thumbnails_root(config)
    thumb_path = thumbs_root / f"{image_id}.webp"
    
    if thumb_path.exists():
        return FileResponse(thumb_path, media_type="image/webp")
    
    # 2. If not, fetch image details to find source file
    stmt = select(ImageModel).options(selectinload(ImageModel.files)).where(ImageModel.id == image_id)
    result = await db.execute(stmt)
    image = result.scalar_one_or_none()
    
    if not image:
        raise HTTPException(status_code=404, detail="Image not found")
        
    # Find best source file: Prefer ORIGINAL, then any RAW, then any Image
    source_file = None
    
    # Try explicit ORIGINAL role
    for f in image.files:
        if f.role == FileRole.ORIGINAL:
            source_file = f
            break
            
    # Try any RAW
    if not source_file:
        for f in image.files:
            if f.format.is_raw:
                source_file = f
                break
                
    # Try any viewable image
    if not source_file:
        for f in image.files:
            if f.format.is_image:
                source_file = f
                break
                
    if not source_file:
        raise HTTPException(status_code=404, detail="No source image found to generate thumbnail")
        
    # 3. Generate Thumbnail
    success = generate_thumbnail(Path(source_file.file_path), thumb_path)
    
    if success and thumb_path.exists():
        return FileResponse(thumb_path, media_type="image/webp")
    else:
        raise HTTPException(status_code=500, detail="Failed to generate thumbnail")

@app.get("/images")
async def get_images(
    offset: int = 0,
    limit: int = 50,
    db: AsyncSession = Depends(get_db)
):
    """
    Get a paginated list of images.
    """
    try:
        # Fetch images with their files eagerly loaded
        stmt = (
            select(ImageModel)
            .options(selectinload(ImageModel.files))
            .offset(offset)
            .limit(limit)
            .order_by(ImageModel.captured_at.desc())
        )
        result = await db.execute(stmt)
        images = result.scalars().all()
        
        # Simple count for total
        count_stmt = select(func.count()).select_from(ImageModel)
        count_result = await db.execute(count_stmt)
        total_count = count_result.scalar()

        return {
            "total": total_count,
            "offset": offset,
            "limit": limit,
            "images": [
                {
                    "id": img.id,
                    "base_name": img.base_name,
                    "subdirectory": img.subdirectory,
                    "captured_at": img.captured_at,
                    "camera_make": img.camera_make,
                    "camera_model": img.camera_model,
                    "lens": img.lens,
                    "rating": img.rating,
                    "file_count": len(img.files),
                    "files": [
                        {
                            "id": f.id,
                            "role": f.role.name,
                            "format": f.format.value
                        } for f in img.files
                    ]
                }
                for img in images
            ]
        }
    except Exception as e:
        logger.error(f"Error fetching images: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")

@app.get("/images/{image_id}")
async def get_image_details(
    image_id: int,
    db: AsyncSession = Depends(get_db)
):
    """
    Get detailed information for a single image, including all its files.
    """
    stmt = select(ImageModel).options(selectinload(ImageModel.files)).where(ImageModel.id == image_id)
    result = await db.execute(stmt)
    image = result.scalar_one_or_none()

    if not image:
        raise HTTPException(status_code=404, detail="Image not found")

    return {
        "id": image.id,
        "base_name": image.base_name,
        "subdirectory": image.subdirectory,
        "captured_at": image.captured_at,
        "camera_make": image.camera_make,
        "camera_model": image.camera_model,
        "lens": image.lens,
        "rating": image.rating,
        "files": [
            {
                "id": f.id,
                "filename": f.filename,
                "file_path": f.file_path,
                "extension": f.extension,
                "role": f.role.name,
                "format": f.format.value,
                "width": f.width,
                "height": f.height,
                "file_size_bytes": f.file_size_bytes
            }
            for f in image.files
        ]
    }

@app.get("/files/{file_id}/serve")
async def serve_file(
    file_id: int,
    db: AsyncSession = Depends(get_db)
):
    """
    Serve the actual file content.
    """
    stmt = select(ImageFileModel).where(ImageFileModel.id == file_id)
    result = await db.execute(stmt)
    file_record = result.scalar_one_or_none()

    if not file_record:
        raise HTTPException(status_code=404, detail="File record not found")

    file_path = Path(file_record.file_path)
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="File not found on disk")

    return FileResponse(file_path)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
