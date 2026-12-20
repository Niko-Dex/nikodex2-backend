from datetime import datetime, timedelta

from sqlalchemy import (
    asc,
    delete,
    desc,
    exists,
    func,
    select,
)
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.orm import selectinload

from common.dto import (
    NikoRequest,
    SortType,
)
from common.helper2 import account_of_type
from common.models import AccountType, Niko, Notd, User, CharacterType
from services._shared import SessionManager
from services.images import delete_image


def get_nikos_wrapper(sort_by: SortType, char_type: int):
    stmt = select(Niko).options(selectinload(Niko.abilities), selectinload(Niko.user))

    if int(char_type) >= 0:
        stmt = stmt.where(Niko.type == CharacterType(int(char_type)))

    if sort_by == SortType.name_ascending:
        stmt = stmt.order_by(asc(Niko.name))
    elif sort_by == SortType.name_descending:
        stmt = stmt.order_by(desc(Niko.name))
    elif sort_by == SortType.recently_added:
        stmt = stmt.order_by(desc(Niko.id))

    return stmt


def get_all(sort_by: SortType, char_type: int):
    with SessionManager() as session:
        stmt = get_nikos_wrapper(sort_by, char_type)
        return session.scalars(stmt).fetchall()


def get_nikos_page(page: int, count: int, sort_by: SortType, char_type: int):
    with SessionManager() as session:
        if int(page) < 1:
            return None
        stmt = (
            get_nikos_wrapper(sort_by, char_type)
            .offset(int(count) * (int(page) - 1))
            .limit(int(count))
        )
        return session.scalars(stmt).fetchall()


def get_random_niko():
    with SessionManager() as session:
        st_random = select(Niko.id).order_by(func.random()).limit(1).subquery()
        stmt = (
            select(Niko)
            .options(selectinload(Niko.abilities), selectinload(Niko.user))
            .join(st_random, Niko.id == st_random.c.id)
        )
        return session.scalars(stmt).one()


def get_notd():
    with SessionManager() as session:
        cnt_stmt = select(func.count()).select_from(Niko)
        cnt = session.scalar(cnt_stmt)
        if cnt is None or cnt <= 0:
            return None

        now_ts = datetime.now()
        latest_chosen_notd_stmt = select(Notd).order_by(desc(Notd.chosen_at)).limit(1)
        latest_chosen_notd = session.scalars(latest_chosen_notd_stmt).all()
        if len(latest_chosen_notd) > 0:
            latest_chosen_ts = latest_chosen_notd[0].chosen_at
            refresh_ts = datetime(
                latest_chosen_ts.year, latest_chosen_ts.month, latest_chosen_ts.day
            ) + timedelta(days=1)

            # not time to refresh yet
            if now_ts < refresh_ts:
                return (get_niko_by_id(id=latest_chosen_notd[0].niko_id), refresh_ts)

        # either db is empty, or it's time to refresh
        new_notd: Niko | None = None
        while True:  #! quite dangerous...
            new_notd_stmt = (
                select(Niko)
                .where(~exists().where(Notd.niko_id == Niko.id))
                .order_by(func.random())
                .limit(1)
            )
            new_notd_list = session.scalars(new_notd_stmt).all()
            if len(new_notd_list) <= 0:
                wipe_notd_stmt = delete(Notd).where(Notd.niko_id > -1)
                session.execute(wipe_notd_stmt)
                session.commit()
            else:
                new_notd = new_notd_list[0]
                break

        new_notd_insert_stmt = insert(Notd).values(niko_id=new_notd.id)
        session.execute(new_notd_insert_stmt)
        session.commit()

        refresh_ts = datetime(now_ts.year, now_ts.month, now_ts.day) + timedelta(days=1)
        return (get_niko_by_id(id=new_notd.id), refresh_ts)


def get_by_name(name: str):
    with SessionManager() as session:
        stmt = (
            select(Niko)
            .options(selectinload(Niko.abilities), selectinload(Niko.user))
            .where(Niko.name.like("%" + name + "%"))
        )
        return session.scalars(stmt).fetchall()


def get_niko_by_id(id: int):
    with SessionManager() as session:
        stmt = (
            select(Niko)
            .options(selectinload(Niko.abilities), selectinload(Niko.user))
            .where(Niko.id == id)
        )
        res = session.scalars(stmt).one_or_none()
        return res


def get_niko_by_userid(user_id: int):
    with SessionManager() as session:
        stmt = (
            select(Niko)
            .options(selectinload(Niko.abilities), selectinload(Niko.user))
            .where(Niko.author_id == user_id)
        )
        return session.scalars(stmt).fetchall()


def get_nikos_count():
    with SessionManager() as session:
        return session.query(func.count(Niko.id)).one()[0]


def insert_niko(req: NikoRequest):
    with SessionManager() as session:
        stmt = insert(Niko).values(
            name=req.name,
            type=req.type,
            description=req.description,
            doc="",
            author="",
            full_desc=req.full_desc,
            author_id=req.author_id,
            is_blacklisted=req.is_blacklisted,
        )

        session.execute(stmt)
        session.commit()
        return {"msg": "Inserted Character."}


def update_niko(id: int, req: NikoRequest, user_id: int):
    with SessionManager() as session:
        user_entity = session.execute(
            select(User).where(User.id == user_id)
        ).scalar_one_or_none()
        entity = session.execute(
            select(Niko).options(selectinload(Niko.user)).where(Niko.id == id)
        ).scalar_one_or_none()

        allowed = False
        if entity is None:
            return {"msg": "This Character does not exist.", "err": True}
        if user_entity is None:
            return {"msg": "Who are you?", "err": True}

        if entity.user is None:
            if account_of_type(user_entity, AccountType.ADMIN):
                allowed = True
        else:
            if entity.user.id != user_id:
                if account_of_type(user_entity, AccountType.ADMIN):
                    allowed = True
            else:
                allowed = True

        if allowed:
            entity.name = req.name
            entity.type=req.type
            entity.description = req.description
            entity.full_desc = req.full_desc
            entity.is_blacklisted = req.is_blacklisted
            if req.author_id is not None and req.author_id >= 0:
                specified_author = session.execute(
                    select(User).where(User.id == req.author_id)
                ).scalar_one_or_none()
                if specified_author is None:
                    return {"msg": "Specified author ID does not exist.", "err": True}
                entity.author_id = req.author_id
                entity.author = ""
            elif entity.author_id is not None:
                entity.author_id = None
                entity.author = req.author_name or ""
            else:
                return {"msg": "Author ID or name must be specified.", "err": True}
            session.commit()
            return {"msg": "Updated Character.", "err": False}
        else:
            return {"msg": "Unauthorized", "err": True}


def delete_niko(user_id: int, id: int, override: bool):
    with SessionManager() as session:
        if not override:
            entity = session.execute(
                select(Niko)
                .options(selectinload(Niko.abilities), selectinload(Niko.user))
                .where(Niko.id == id and Niko.author_id == user_id)
            ).one_or_none()
        else:
            entity = session.get(Niko, id)

        if entity is None:
            return None

        # Check if it exists in the Notd.
        if notd_result := session.execute(
            select(Notd).where(Notd.niko_id == id)
        ).scalar_one_or_none():
            session.delete(notd_result)
        session.commit()

        delete_image(id)
        session.delete(entity)
        session.commit()

        return entity
