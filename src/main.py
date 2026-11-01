#!/bin/python3
from __future__ import annotations
from tkinter.filedialog import askdirectory
from time import sleep, perf_counter
import tkinter as tk
import sys
import os


OLD_CWD_PATH:str = os.getcwd()
os.chdir(os.path.dirname(os.path.abspath(os.path.realpath(__file__))))

from file_explorer.expanded_explorer import ExpandedExplorer, isfolder, Item
from bettertk.betterframe import make_bind_frame
from bettertk.betterframe import BetterFrame
from bettertk.betterscrollbar import BetterScrollBarVertical, \
                                     BetterScrollBarHorizontal
from bettertk.messagebox import askyesno, tell as telluser
from bettertk.bettertext import BetterText
from bettertk import BetterTk
from bettertk import notebook
from plugins import VirtualEvents
from settings.settings import curr as settings

from bettertk.terminaltk.ipc import IPC, Event, SIGUSR1, close_all_ipcs
from plugins import plugins
import tk_thread_gc


notebook.CONTROL_T:bool = True
notebook.CONTROL_W:bool = True
notebook.TAB_CONTROLS:bool = True
notebook.CONTROL_NUMBERS_CONTROLS:bool = True
notebook.CONTROL_NUMBERS_RESTRICT:bool = False
notebook.HIDE_SCROLLBAR:bool = False


def FakeBetterText(master:tk.Misc=None, **kwargs:dict) -> tk.Text:
    kwargs.pop("cursor_room")
    kwargs.pop("xscroll_speed")
    kwargs.pop("yscroll_speed")
    kwargs.pop("width")
    kwargs.pop("height")
    if "padx" in kwargs:
        if isinstance(kwargs["padx"], tuple|list):
            kwargs["padx"] = kwargs["padx"][0]
    return tk.Text(master, **args)
# BetterText = FakeBetterText


def remove_duplicates(array:list[object]) -> list[object]:
    seen:set[object] = set()
    ret:list[object] = []
    for obj in array:
        if obj not in seen:
            seen.add(obj)
            ret.append(obj)
    return ret


class App:
    __slots__ = "root", "explorer", "notebook", "text_to_page", \
                "explorer_frame", "expand_later", "add_later"

    def __init__(self, ipc:IPC) -> App:
        self.expand_later:set[str] = set()
        self.add_later:list[str] = []
        self.text_to_page:dict[tk.Text:notebook.NotebookPage] = {}
        self.root:BetterTk = BetterTk(className="Bismuth-184")
        tk_thread_gc.enable(self.root)
        self.root.title("Bismuth-184")
        self.root.iconphoto(False, "sprites/Bismuth_184.ico")
        self.root.protocol("WM_DELETE_WINDOW", self.root_close)
        self.root.geometry(f"+{settings.window.x}+{settings.window.y}")
        if ipc:
            ipc.bind("focus", lambda e: self.focus_force(), threaded=False)
            ipc.bind("open", lambda e: self.open(e.data), threaded=False)
            self.root.after(100, self._check_ipc_queue, ipc)
        pannedwindow = tk.PanedWindow(self.root, orient="horizontal", bd=0,
                                      height=settings.window.height,
                                      sashwidth=4, bg="grey")
        pannedwindow.pack(fill="both", expand=True)

        self.notebook = notebook.Notebook(pannedwindow, scrolled=True,
                                          font=settings.window.font)
        self.notebook.bind("<<Tab-Create>>", lambda _: self.new_tab())
        self.notebook.bind("<<Tab-Switched>>", self.change_selected_tab)
        self.notebook.bind("<<Close-All>>", self.root_close)
        self.notebook.on_try_close = self.close_tab

        left_frame:tk.Frame = tk.Frame(pannedwindow, bd=0, bg="black",
                                       highlightthickness=0)
        left_frame.grid_columnconfigure((1,3), uniform=1)
        add = tk.Button(left_frame, text="Add Folder", bg="black", fg="white",
                        activebackground="grey", activeforeground="white",
                        highlightthickness=0, takefocus=False, relief="flat",
                        command=self.explorer_add_folder,
                        font=settings.window.font)
        add.grid(row=1, column=1, sticky="news")
        sep = tk.Canvas(left_frame, bg="grey", bd=0, highlightthickness=0,
                        width=1, height=1)
        sep.grid(row=1, column=2, sticky="news")
        sep = tk.Canvas(left_frame, bg="grey", bd=0, highlightthickness=0,
                        width=1, height=1)
        sep.grid(row=2, column=1, columnspan=3, sticky="news")
        rem = tk.Button(left_frame, text="Remove Folder", bg="black",
                        activebackground="grey", activeforeground="white",
                        highlightthickness=0, takefocus=False, fg="white",
                        command=self.explorer_remove_folder, relief="flat",
                        font=settings.window.font)
        rem.grid(row=1, column=3, sticky="news")
        left_frame.grid_rowconfigure(3, weight=1)
        left_frame.grid_columnconfigure((1, 3), weight=1)
        self.explorer_frame = BetterFrame(left_frame, bg="black",
                                     HScrollBarClass=BetterScrollBarHorizontal,
                                     VScrollBarClass=BetterScrollBarVertical,
                                     hscroll=True, vscroll=True)
        self.explorer_frame.grid(row=3, column=1, columnspan=3, sticky="news")
        self.explorer_frame.config(hide_hscroll=settings.explorer.hide_h_scroll,
                                   hide_vscroll=settings.explorer.hide_v_scroll)
        VirtualEvents(self.explorer_frame) # Must be before the BindFrame
        make_bind_frame(self.explorer_frame)
        self.explorer = ExpandedExplorer(self.explorer_frame,
                                         font=settings.explorer.font,
                                         monofont=settings.explorer.monofont)
        self.explorer_frame.bind("<<Explorer-Open>>", self.open_tab_explorer)
        self.explorer_frame.bind("<<Explorer-Expanded>>",
                                 lambda _: self._explorer_expand())

        pannedwindow.add(left_frame, sticky="news",
                         width=settings.explorer.width)
        pannedwindow.add(self.notebook, sticky="news",
                         width=settings.notebook.width)

    def init(self) -> None:
        self._set_explorer_state(settings.explorer.added,
                                 settings.explorer.expanded)
        self._set_notebook_state(settings.notebook.open)
        for text, page in self.text_to_page.items():
            if text.filepath == settings.window.focused_text:
                page.focus()
                break

    # Helpers
    @staticmethod
    def get_filename(filepath:str) -> str:
        if not filepath:
            return "Untitled"
        return filepath.split("/")[-1].split("\\")[-1]

    def page_to_text(self, page:notebook.NotebookPage) -> tk.Text:
        if page is None:
            return None
        for text, p in self.text_to_page.items():
            if p == page:
                return text
        raise KeyError("InternalError")

    # Tab management
    def new_tab(self) -> tk.Text:
        # Create page and add text box
        page:NotebookPage = self.notebook.tab_create()
        page.page_frame.config(bg="black") # Less eye burning
        text:tk.Text = BetterText(page.page_frame, highlightthickness=0, bd=0,
                                  font=settings.editor.font,
                                  cursor_room=settings.editor.cursor_room,
                                  blockcursor=settings.editor.blockcursor,
                                  padx=settings.editor.padx,
                                  xscroll_speed=settings.editor.xscroll_speed,
                                  yscroll_speed=settings.editor.yscroll_speed)
        text.plugin:Plugin = None
        if isinstance(text, BetterText):
            text.assume_monospaced()
        page.add_frame(text)
        # Set up plugin and key attributes
        text.inserted_default:bool = False
        text.filepath:str = ""
        self.text_to_page[text] = page
        self.plugin_manage(text)
        # Focus
        page.focus()
        text.focus_force()
        # Bind
        text.bind("<<Saved-File>>", self.maybe_change_plugin, add=True)
        text.bind("<<Opened-File>>", self.maybe_change_plugin, add=True)
        text.bind("<<Modified-Change>>", self.rename_tab, add=True)
        return text

    def maybe_change_plugin(self, event:tk.Event) -> None:
        self.plugin_manage(event.widget)
        if not event.widget.inserted_default:
            event.widget.inserted_default:bool = True
            if event.widget.get("1.0", "end -1c"):
                return None
            event.widget.event_generate("<<Force-Set-Data>>",
                                        data=event.widget.plugin.DEFAULT_CODE)

    def plugin_manage(self, text:tk.Text) -> None:
        old:Plugin = getattr(text, "plugin")
        for Plugin in plugins:
            if Plugin.can_handle(text.filepath):
                # If same plugin, nop
                if old.__class__ == Plugin:
                    return None
                # Detach the old
                if old is not None:
                    old.detach()
                # Attach the new
                Plugin(self.text_to_page[text].page_frame, text).attach()
                return None

    def change_selected_tab(self, event:tk.Event=None) -> None:
        if self.notebook.curr_page is None:
            return None
        self.page_to_text(self.notebook.curr_page).focus_set()

    def rename_tab(self, event:tk.Event) -> None:
        filename:str = self.get_filename(event.widget.filepath)
        if event.widget.edit_modified():
            filename:str = f"*{filename}*"
        self.text_to_page[event.widget].rename(filename)

    def close_tab(self, page:NotebookPage) -> bool:
        text:tk.Text = self.page_to_text(page)
        if text.edit_modified():
            title:str = "Close unsaved text?"
            msg:str = "Are you sure you want to\nclose this unsaved page?"
            allow = askyesno(self.root, title=title, message=msg, center=True,
                             icon="warning", center_widget=text)
            if not allow:
                return True
        plugin:Plugin = getattr(text, "plugin")
        if plugin is not None:
            text.plugin.destroy()
        self.text_to_page.pop(text)
        text.destroy()
        return False

    def open_tab_explorer(self, _:tk.Event) -> None:
        path:str = self.explorer.selected.item.fullpath
        self.open_tab(path)

    def open_tab(self, filepath:str) -> None:
        for text, page in self.text_to_page.items():
            if text.filepath == filepath:
                page.focus()
                return None
        text:tk.Text = self.new_tab()
        text.event_generate("<<Force-Open>>", data=filepath)

    def open(self, path:str) -> None:
        """
        Open a file/folder with this editor
        """
        path:str = os.path.realpath(path)
        if os.path.isfile(path):
            self.open_tab(path)
        elif os.path.isdir(path):
            path:str = os.path.abspath(path)
            if path not in self._get_explorer_added():
                self.explorer.add(path, expand=True)
        else:
            raise RuntimeError(f"Unknown type for {path!r}")

    # Handle the get/set state
    def root_close(self, event:tk.Event=None) -> str:
        # Unmaximise window to get its width, height, x, y
        self.root.notmaximised(wait=True)
        self.root.update_idletasks()

        added, expanded = self._get_explorer_state()
        if hasattr(self.explorer_frame, "outter"):
            true_explorer_frame:tk.Frame = self.explorer_frame.outter
        else:
            # Unimplemented - depricated
            true_explorer_frame:tk.Frame = self.explorer_frame.master_frame
        curr_text:tk.Text = self.page_to_text(self.notebook.curr_page)
        curr_text_path:str = None if curr_text is None else curr_text.filepath
        # Update settings.explorer
        settings.explorer.width = true_explorer_frame.winfo_width()
        # Update settings.notebook
        settings.notebook.width = self.notebook.winfo_width()
        settings.notebook.open = self._get_notebook_state()
        # Update settings.explorer
        settings.explorer.expanded = expanded
        settings.explorer.added = added
        # Update settings.window
        size, x, y = self.root.geometry().split("+")
        width, height = size.split("x")
        settings.window.x, settings.window.y = int(x), int(y)
        settings.window.height = self.root.winfo_height()
        settings.window.focused_text = curr_text_path
        # Save settings
        settings.save()

        # Destroy+cleanup plugins
        for text in self.text_to_page:
            plugin:Plugin = getattr(text, "plugin")
            if plugin:
                plugin.destroy()
            text.destroy()

        self.root.destroy()
        return "break"

    # Add remove folder in explorer
    def explorer_remove_folder(self) -> None:
        if self.explorer.selected is None:
            return None
        selected:Item = self.explorer.selected.item
        if selected not in self.explorer.root.children:
            return None
        self.explorer.remove(selected)

    def explorer_add_folder(self) -> None:
        path:str = askdirectory(master=self.root)
        path:str = os.path.realpath(os.path.expanduser(path))
        if not path:
            return None
        if path in self._get_explorer_added():
            return None
        self.explorer.add(path, expand=True)

    def _get_explorer_added(self) -> list[str]:
        # Must return a list because order matters
        item_getpath:Callable[Item,str] = lambda item: item.fullpath
        return list(map(item_getpath, self.explorer.root.children))

    # Expand folder in explorer
    def _explorer_expand(self, expanded:list[str]=None) -> None:
        if expanded is not None:
            self.expand_later.update(set(expanded))
        changed:bool = True
        while self.expand_later and changed:
            changed:bool = False
            for item, _ in self.explorer.root.recurse_children(withself=False):
                if isfolder(item) and (item.fullpath in self.expand_later):
                    self.expand_later.remove(item.fullpath)
                    self.explorer.expand(item)
                    changed:bool = True

    # Get/set state
    def _get_notebook_state(self) -> list[tuple]:
        opened:list[tuple] = []
        for page in self.notebook.iter_pages():
            text:tk.Text = self.page_to_text(page)
            plugin_state:object = text.plugin.get_state()
            opened.append(plugin_state)
        return opened

    def _set_notebook_state(self, opened:list[tuple]) -> None:
        for i, plugin_state in enumerate(opened):
            text:tk.Text = self.new_tab()
            text.inserted_default:bool = True
            try:
                text.plugin.set_state(plugin_state)
            except Exception as error:
                if hasattr(text, "report_full_exception"):
                    text.report_full_exception(error)
                else:
                    text._report_exception()

    def _get_explorer_state(self) -> tuple[list[str],list[str]]:
        added:list[str] = self._get_explorer_added()
        expanded:list[str] = []
        for item, _ in self.explorer.root.recurse_children(withself=False):
            if isfolder(item) and item.expanded:
                expanded.append(item.fullpath)
        # expanded.extend(filter(os.path.isdir, self.expand_later))
        expanded.extend(self.expand_later)
        return remove_duplicates(added+self.add_later), \
               remove_duplicates(expanded)

    def _set_explorer_state(self, added:list[str], expanded:list[str]) -> None:
        self._explorer_expand(expanded)
        self.add_later.extend(added)
        self._do_add_later()

    def _do_add_later(self) -> None:
        for path in self.add_later:
            success:bool = self.explorer.add(path)
            if success:
                self.add_later.remove(path)
                self._explorer_expand()
                return self._do_add_later()
        if self.add_later:
            self.root.after(300, self._do_add_later)

    # The mainloop function
    def mainloop(self) -> None:
        self.root.mainloop()

    # IPC Messages
    def _check_ipc_queue(self, ipc:IPC) -> None:
        try:
            ipc.call_queued_events()
        finally:
            self.root.after(200, self._check_ipc_queue, ipc)

    def focus_force(self) -> None:
        # Bring to current workspace
        self.root.move_to_current_workspace()
        # Bring to top
        self.root.attributes("-topmost", True)
        self.root.attributes("-topmost", False)
        # Focus the root
        self.root.focus_force()
        # Focus the correct text box
        for text, page in self.text_to_page.items():
            if page == self.notebook.curr_page:
                text.focus_set()
                break


if __name__ == "__main__":
    def start(ipc:IPC=None) -> tuple[App,IPC]:
        return App(ipc)

    def init(app:App) -> tuple[App,IPC]:
        app.init()
        for path in sys.argv[1:]:
            if path == "--no-focus": continue
            app.open(os.path.join(OLD_CWD_PATH, path))
        return app

    def run(app:App) -> None:
        try:
            app.mainloop()
        except KeyboardInterrupt:
            return None
        finally:
            tk_thread_gc.disable()

    def force_singleton() -> IPC:
        # return None # For debugging
        with IPC.master_lock_file("bismuth-184", "startup.lock"):
            ipc:IPC = IPC("bismuth-184", sig=SIGUSR1)
            # If this process is the first one:
            if len(ipc.find_where("others")) == 0:
                return ipc
            # Otherwise send events to first process (hope it isn't misbehaving)
            else:
                args:list[str] = sys.argv[1:]
                if "--no-focus" in args:
                    args.remove("--no-focus")
                else:
                    ipc.event_generate("focus", where="others")
                for arg in args:
                    path:str = os.path.join(OLD_CWD_PATH, arg)
                    ipc.event_generate("open", where="others", data=path)
                raise SystemExit()

    import disable_io_errors
    disable_io_errors.enable()
    from err_handler import RunManager
    manager:RunManager = RunManager()
    manager.register(force_singleton)
    manager.register(start, exit_on_error=True)
    manager.register(init)
    manager.register(run)
    manager.exec()
    with manager.error_catcher():
        close_all_ipcs()
