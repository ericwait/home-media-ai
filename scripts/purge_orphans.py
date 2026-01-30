import asyncio
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from home_media.config import load_config, get_db_config
from home_media.db.models import ImageModel, FileFormat
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

async def purge_orphans():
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
        
        ids_to_delete = []
        
        for img in images:
            files = img.files
            if not files:
                ids_to_delete.append(img.id)
                continue

            # Check if has ANY viewable format
            has_viewable = any(f.format.is_image for f in files)
            
            if not has_viewable:
                print(f"Marking for deletion: ID {img.id} ({img.base_name}) - Files: {[f.format.value for f in files]}")
                ids_to_delete.append(img.id)
        
        if not ids_to_delete:
            print("No orphans found.")
            return

        print(f"Found {len(ids_to_delete)} orphaned images to delete.")
        
        # Delete them
        # We delete the ImageModel; the cascade should handle ImageFileModel if configured, 
        # but let's check models.py: 
        # files: Mapped[List["ImageFileModel"]] = relationship(back_populates="image", cascade="all, delete-orphan")
        # Yes, cascade is set.
        
        for img_id in ids_to_delete:
            img_to_del = await session.get(ImageModel, img_id)
            if img_to_del:
                await session.delete(img_to_del)
        
        await session.commit()
        print("Deletion complete.")

if __name__ == "__main__":
    asyncio.run(purge_orphans())
