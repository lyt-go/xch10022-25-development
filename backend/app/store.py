"""Durable module records; a write transaction holds its snapshot through validation."""

from contextlib import closing, contextmanager
from contextvars import ContextVar
import json
import os
from pathlib import Path
import sqlite3
import threading

from app.seed import SEED_ROWS


class Store:
    def __init__(self):
        self.path = Path(os.environ.get("WORKBENCH_DB", "runtime/workbench.sqlite3"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.active = ContextVar("workbench_transaction", default=None)
        # uvicorn 多线程下首批请求可能并发触发初始化，用锁保证建表只做一次。
        self._init_lock = threading.Lock()
        with self._init_lock, closing(self.connect()) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS modules (name TEXT PRIMARY KEY, records TEXT NOT NULL)"
            )
            # 新版本引入的模块在旧库中不存在，用 INSERT OR IGNORE 补齐，
            # 已存在的业务数据保持原样不被种子覆盖。
            db.executemany(
                "INSERT OR IGNORE INTO modules VALUES (?,?)",
                [
                    (name, json.dumps(rows, ensure_ascii=False))
                    for name, rows in SEED_ROWS.items()
                ],
            )

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    @contextmanager
    def edit(self, module):
        """业务写入事务。

        支持嵌套与跨模块：最外层开启一次 ``BEGIN IMMEDIATE`` 并托管所有
        被纳入事务的模块快照；内层 ``edit`` 只把新模块登记进同一事务，
        不另开连接、不重置上下文，全部改动在最外层退出时一次提交。
        """
        active = self.active.get()
        if active is not None:
            depth, db, records = active
            if module not in records:
                records[module] = self.read(db, module)
            # 嵌套期间只增加深度，绝不能 reset 上下文，
            # 否则外层提交时会读到被重置后的空事务。
            self.active.set((depth + 1, db, records))
            try:
                yield
            finally:
                self.active.set((depth, db, records))
            return

        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            records = {module: self.read(db, module)}
            token = self.active.set((1, db, records))
            try:
                yield
                for name, rows in records.items():
                    db.execute(
                        "UPDATE modules SET records=? WHERE name=?",
                        (json.dumps(rows, ensure_ascii=False), name),
                    )
            finally:
                self.active.reset(token)

    @staticmethod
    def read(db, module):
        row = db.execute(
            "SELECT records FROM modules WHERE name=?", (module,)
        ).fetchone()
        return json.loads(row[0]) if row else []

    def module_names(self):
        return sorted(SEED_ROWS)

    def rows(self, module):
        active = self.active.get()
        if active:
            _depth, db, records = active
            # 已纳入事务的模块返回可写快照，其余模块只读直读数据库。
            return records[module] if module in records else self.read(db, module)
        with closing(self.connect()) as db:
            return self.read(db, module)

    def find(self, module, entry_id):
        return next((row for row in self.rows(module) if row["id"] == entry_id), None)

    def overview(self):
        with closing(self.connect()) as db:
            modules = []
            for key, encoded in db.execute(
                "SELECT name, records FROM modules ORDER BY name"
            ):
                rows = json.loads(encoded)
                modules.append(
                    dict(
                        name=key,
                        created=len(rows),
                        pending=sum(bool(r.get("pending")) for r in rows),
                        abnormal=sum(bool(r.get("abnormal")) for r in rows),
                    )
                )
        cards = [{"label": "业务模块", "value": len(modules)}]
        for field, label in [
            ("created", "记录总数"),
            ("pending", "待处理"),
            ("abnormal", "异常量"),
        ]:
            cards.append({"label": label, "value": sum(row[field] for row in modules)})
        return {"cards": cards, "modules": modules}


store = Store()
