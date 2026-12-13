"""Knowledge base ingestion and lexical retrieval.

Retrieval is lexical (ILIKE) in P0. pgvector support depends on the Azure
PostgreSQL instance; until then, no embeddings run on the VPS.
"""

from __future__ import annotations

import uuid

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound, PermissionDenied
from app.models.classroom import ClassroomMember
from app.models.enums import DocumentStatus, KnowledgeScope, MemberStatus, UserRole
from app.models.knowledge import KnowledgeChunk, KnowledgeDocument
from app.models.user import User
from app.schemas.knowledge import KnowledgeSearchHit
from app.services.access import (
    require_classroom_manager,
    require_student_relationship,
    resolve_classroom_access,
)
from app.services.extraction import chunk_text, extract_text
from app.services.knowledge_scope import validate_scope_targets
from app.services.storage import ALLOWED_MATERIAL_TYPES, StorageProvider


def _like_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class KnowledgeService:
    async def ingest(
        self,
        session: AsyncSession,
        *,
        storage: StorageProvider,
        user: User,
        scope: KnowledgeScope,
        title: str,
        upload,
        classroom_id: uuid.UUID | None,
        student_id: uuid.UUID | None,
        max_upload_size: int,
    ) -> KnowledgeDocument:
        # Reject invalid combinations before anything is written to disk.
        validate_scope_targets(scope=scope, classroom_id=classroom_id, student_id=student_id)
        if scope == KnowledgeScope.CLASSROOM:
            assert classroom_id is not None
            await require_classroom_manager(
                session, user=user, classroom_id=classroom_id
            )
        else:
            assert student_id is not None
            await require_student_relationship(session, user=user, student_id=student_id)

        stored = await storage.save_stream(
            upload,
            category="materials",
            original_filename=upload.filename or "material",
            content_type=upload.content_type or "application/octet-stream",
            max_bytes=max_upload_size,
            allowed_types=ALLOWED_MATERIAL_TYPES,
        )

        document = KnowledgeDocument(
            organisation_id=user.organisation_id,
            scope=scope,
            classroom_id=classroom_id,
            student_id=student_id,
            title=title.strip()[:255],
            original_filename=stored.original_filename,
            storage_key=stored.key,
            content_type=stored.content_type,
            size_bytes=stored.size,
            status=DocumentStatus.PROCESSING,
            created_by_id=user.id,
        )
        session.add(document)
        await session.commit()
        await session.refresh(document)

        try:
            text = await extract_text(storage.absolute_path(stored.key), stored.content_type)
            chunks = chunk_text(text)
            if not chunks:
                raise ValueError("No readable text was found in this document.")
        except Exception:
            document.status = DocumentStatus.FAILED
            document.error = "Text extraction failed."
            await session.commit()
            raise

        for index, (start, end, content) in enumerate(chunks):
            session.add(
                KnowledgeChunk(
                    document_id=document.id,
                    chunk_index=index,
                    content=content,
                    char_start=start,
                    char_end=end,
                )
            )
        document.status = DocumentStatus.INDEXED
        document.char_count = len(text)
        await session.commit()
        await session.refresh(document)
        return document

    async def list_documents(
        self,
        session: AsyncSession,
        *,
        user: User,
        classroom_id: uuid.UUID | None = None,
        student_id: uuid.UUID | None = None,
    ) -> list[KnowledgeDocument]:
        query = select(KnowledgeDocument).where(
            KnowledgeDocument.organisation_id == user.organisation_id
        )
        if user.role == UserRole.STUDENT:
            query = query.where(
                or_(
                    KnowledgeDocument.student_id == user.id,
                    KnowledgeDocument.classroom_id.in_(self._student_classroom_ids(user.id)),
                )
            )
        if classroom_id:
            if user.role == UserRole.STUDENT:
                await resolve_classroom_access(session, user=user, classroom_id=classroom_id)
            else:
                await require_classroom_manager(
                    session, user=user, classroom_id=classroom_id
                )
            query = query.where(KnowledgeDocument.classroom_id == classroom_id)
        if student_id:
            if user.role != UserRole.STUDENT:
                await require_student_relationship(
                    session, user=user, student_id=student_id
                )
            query = query.where(KnowledgeDocument.student_id == student_id)
        query = query.order_by(KnowledgeDocument.created_at.desc())
        return list((await session.execute(query)).scalars().all())

    @staticmethod
    def _student_classroom_ids(user_id: uuid.UUID):
        return (
            select(ClassroomMember.classroom_id)
            .where(
                ClassroomMember.user_id == user_id,
                ClassroomMember.status == MemberStatus.ACTIVE,
            )
            .scalar_subquery()
        )

    async def get_document(
        self, session: AsyncSession, *, user: User, document_id: uuid.UUID
    ) -> KnowledgeDocument:
        document = await session.get(KnowledgeDocument, document_id)
        if document is None or document.organisation_id != user.organisation_id:
            raise NotFound("Knowledge document was not found.")
        if user.role == UserRole.STUDENT:
            allowed = document.student_id == user.id
            if not allowed and document.classroom_id is not None:
                member = (
                    await session.execute(
                        select(ClassroomMember.id).where(
                            ClassroomMember.classroom_id == document.classroom_id,
                            ClassroomMember.user_id == user.id,
                            ClassroomMember.status == MemberStatus.ACTIVE,
                        )
                    )
                ).scalar_one_or_none()
                allowed = member is not None
            if not allowed:
                raise PermissionDenied("You cannot access this document.")
        return document

    async def search(
        self,
        session: AsyncSession,
        *,
        user: User,
        query: str,
        classroom_id: uuid.UUID | None = None,
        student_id: uuid.UUID | None = None,
        limit: int = 5,
    ) -> list[KnowledgeSearchHit]:
        pattern = f"%{_like_escape(query.strip())}%"
        statement = (
            select(KnowledgeChunk, KnowledgeDocument)
            .join(KnowledgeDocument, KnowledgeChunk.document_id == KnowledgeDocument.id)
            .where(
                KnowledgeDocument.organisation_id == user.organisation_id,
                KnowledgeDocument.status == DocumentStatus.INDEXED,
                KnowledgeChunk.content.ilike(pattern, escape="\\"),
            )
        )
        if user.role == UserRole.STUDENT:
            statement = statement.where(
                or_(
                    KnowledgeDocument.student_id == user.id,
                    KnowledgeDocument.classroom_id.in_(self._student_classroom_ids(user.id)),
                )
            )
            if student_id and student_id != user.id:
                raise PermissionDenied("Students can only search their own materials.")
        elif student_id:
            await require_student_relationship(session, user=user, student_id=student_id)
            statement = statement.where(KnowledgeDocument.student_id == student_id)
        if classroom_id:
            await require_classroom_manager(
                session, user=user, classroom_id=classroom_id
            )
            statement = statement.where(KnowledgeDocument.classroom_id == classroom_id)

        statement = statement.order_by(KnowledgeDocument.created_at.desc()).limit(limit)
        rows = (await session.execute(statement)).all()
        return [
            KnowledgeSearchHit(
                document_id=document.id,
                document_title=document.title,
                chunk_index=chunk.chunk_index,
                excerpt=chunk.content[:600],
                score=1.0,
            )
            for chunk, document in rows
        ]

    async def authorised_excerpts(
        self,
        session: AsyncSession,
        *,
        user: User,
        document_ids: list[uuid.UUID],
        limit: int = 5,
    ) -> list[str]:
        excerpts: list[str] = []
        for document_id in document_ids[:limit]:
            document = await self.get_document(session, user=user, document_id=document_id)
            chunks = (
                (
                    await session.execute(
                        select(KnowledgeChunk)
                        .where(KnowledgeChunk.document_id == document.id)
                        .order_by(KnowledgeChunk.chunk_index)
                        .limit(3)
                    )
                )
                .scalars()
                .all()
            )
            excerpts.append(f"{document.title}\n" + "\n".join(chunk.content for chunk in chunks))
        return excerpts
