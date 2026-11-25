"""Bounded, asynchronous history browsing for the existing log screens."""
import asyncio

import flet as ft

from backend.api_client import BackendError


class LogView(ft.View):
    def bind_history(self, page, client, kind, column, render):
        cursors = [None]
        busy = False
        column.controls = [ft.ProgressBar()]
        older = ft.TextButton("Older")
        newer = ft.TextButton("Newer")
        pagination = ft.Row([newer, older], alignment=ft.MainAxisAlignment.CENTER)

        async def load(direction=0, refresh=False):
            nonlocal busy
            if busy or self not in page.views:
                return
            busy = True
            try:
                cursor = None if refresh else (
                    next_cursor if direction > 0 else cursors[-2] if direction < 0 else cursors[-1]
                )
                result = await asyncio.to_thread(client.entries, kind, cursor, refresh)
                if self not in page.views:
                    return
                if refresh:
                    cursors[:] = [None]
                elif direction > 0:
                    cursors.append(cursor)
                elif direction < 0:
                    cursors.pop()
                set_cursor(result["next_before"])
                render(result["rows"])
                if older.visible or newer.visible:
                    column.controls.append(pagination)
                self.update()
            except BackendError as exc:
                if self in page.views:
                    if column.controls and isinstance(column.controls[0], ft.ProgressBar):
                        column.controls = [ft.Text(str(exc))]
                        self.update()
                    else:
                        page.show_dialog(ft.SnackBar(ft.Text(str(exc))))
            finally:
                busy = False

        next_cursor = None

        def set_cursor(value):
            nonlocal next_cursor
            next_cursor = value
            older.visible = value is not None
            newer.visible = len(cursors) > 1

        async def initial():
            await load()

        async def refresh(_event):
            await load(refresh=True)

        async def load_older(_event):
            if next_cursor is not None:
                await load(direction=1)

        async def load_newer(_event):
            if len(cursors) > 1:
                await load(direction=-1)

        older.on_click = load_older
        newer.on_click = load_newer
        self.load_entries = initial
        return refresh
