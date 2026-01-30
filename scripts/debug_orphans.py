import asyncio
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload
from home_media.config import load_config, get_db_config
from home_media.db.models import ImageModel, ImageFileModel, FileRole, FileFormat
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

async def check_orphans():
    config = load_config()
    db_config = get_db_config(config)
    
    # Connect to Dev DB
    db_name = db_config.get('name_dev', 'home_media_dev')
    user = db_config['user']
    password = db_config['password']
    host = db_config['host']
    port = db_config['port']
    DATABASE_URL = f"postgresql+asyncpg://{user}:{password}@{host}:{port}/{db_name}"
    
    engine = create_async_engine(DATABASE_URL)
    AsyncSessionLocal = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    async with AsyncSessionLocal() as session:
        # Fetch all images with their files
        stmt = select(ImageModel).options(selectinload(ImageModel.files))
        result = await session.execute(stmt)
        images = result.scalars().all()
        
        orphan_count = 0
        xmp_only_count = 0
        
        print(f"Total Images in DB: {len(images)}")
        
        for img in images:
            files = img.files
            if not files:
                print(f"Image {img.id} ({img.base_name}) has NO files.")
                continue

            # Check for viewable formats
            has_viewable = any(f.format.is_image for f in files)
            
            # Check for sidecar only
            is_only_xmp = all(f.format == FileFormat.XMP for f in files)
            
            if not has_viewable:
                orphan_count += 1
                formats = [f.format.value for f in files]
                print(f"Orphan ID: {img.id} | Base: {img.base_name} | Files: {formats}")
                
                if is_only_xmp:
                    xmp_only_count += 1

        print("-" * 30)
        print(f"Images without viewable files: {orphan_count}")
        print(f"Images with ONLY XMP files: {xmp_only_count}")

if __name__ == "__main__":
    asyncio.run(check_orphans())
