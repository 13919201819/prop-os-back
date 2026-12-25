import asyncio
from sqlalchemy import text
from app.db.session import engine

async def main():
    async with engine.connect() as conn:
        r1 = await conn.execute(text("SELECT column_name, data_type FROM information_schema.columns WHERE table_name = 'project_documents'"))
        print('project_documents columns:')
        for row in r1.fetchall():
            print(' ', row)

        r2 = await conn.execute(text("SELECT column_name, data_type FROM information_schema.columns WHERE table_name = 'document_vector_chunks'"))
        print('\ndocument_vector_chunks columns:')
        for row in r2.fetchall():
            print(' ', row)

if __name__ == '__main__':
    asyncio.run(main())
