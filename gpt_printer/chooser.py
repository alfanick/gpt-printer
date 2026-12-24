"""GTK4 chooser. Only explicit Attach and Send actions call the delivery bridge."""

import threading

import gi

from . import jobs
from .desktop import CHAT

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

# A second window can open while a dismissed window's status check is in flight.
_status_lock = threading.Lock()

CSS = """
.print-dialog, .print-dialog headerbar {
  background: @theme_bg_color;
  color: @theme_fg_color;
}
.print-dialog headerbar {
  border-bottom: 1px solid alpha(@theme_fg_color, .12);
  box-shadow: none;
  padding: 4px 12px;
}
.print-dialog headerbar .heading { font-size: 1.13em; font-weight: bold; }
.print-dialog .subtle { opacity: .72; font-size: .94em; }
.print-dialog .filename, .print-dialog .caption { font-weight: bold; }
.print-dialog .status-dot { font-size: 1.2em; }
.print-dialog .online { color: #20ac82; }
.print-dialog .preview {
  background-color: mix(@theme_bg_color, @theme_fg_color, .065);
  border-right: 1px solid alpha(@theme_fg_color, .11);
  padding: 22px 26px 16px;
}
.print-dialog .page {
  background: white;
  box-shadow: 0 2px 4px alpha(black,.14), 0 5px 15px alpha(black,.08);
}
.print-dialog .form { padding: 24px; }
.print-dialog .actions {
  padding: 14px 22px;
  border-top: 1px solid alpha(@theme_fg_color, .12);
}
.print-dialog .editor {
  border-radius: 8px;
  border: 1px solid alpha(@theme_fg_color, .22);
  background: @theme_base_color;
}
.print-dialog .editor:focus-within {
  border-color: @theme_selected_bg_color;
  box-shadow: 0 0 0 1px @theme_selected_bg_color;
}
.print-dialog textview, .print-dialog textview text { background: transparent; }
.print-dialog .placeholder { margin: 11px; color: alpha(@theme_text_color,.6); }
.print-dialog button.action { padding: 7px 15px; border-radius: 8px; }
.print-dialog dropdown > button { padding: 7px 10px; border-radius: 8px; }
.print-dialog .format button { padding: 8px 12px; }
.print-dialog .format button:checked {
  background: alpha(@theme_selected_bg_color,.13);
  box-shadow: inset 0 0 0 1px @theme_selected_bg_color;
  border-color: @theme_selected_bg_color;
}
.print-dialog .notice { padding: 0 24px 14px; }
"""


def _label(text="", *classes):
    return Gtk.Label(label=text, xalign=0, css_classes=list(classes))


def _column(spacing=8, **options):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing, **options)


def _button(label, icon, cls=Gtk.Button):
    button = cls()
    row = Gtk.Box(spacing=7, halign=Gtk.Align.CENTER)
    row.append(Gtk.Image.new_from_icon_name(icon))
    row.append(_label(label))
    button.set_child(row)
    return button


def _short(value, length=36):
    value = " ".join(value.split())
    return value if len(value) <= length else value[: length - 1] + "…"


class Chooser(Gtk.ApplicationWindow):
    """Keep all GTK access on the main thread, including success and error callbacks."""

    def __init__(self, application, job, bridge, finished):
        super().__init__(
            application=application,
            title="Print to ChatGPT",
            default_width=798,
            default_height=541,
        )
        self.job, self.bridge, self.finished = job, bridge, finished
        self.closed = self.busy = self.checking = self.attempted = False
        self.pages = self.page = self.query = 0
        self.connection = {}
        self.results = []
        self.add_css_class("print-dialog")
        self.connect("close-request", self._cancel)

        header = Gtk.HeaderBar()
        header.set_title_widget(Gtk.Box())
        brand = Gtk.Box(spacing=10, margin_start=6)
        brand.append(Gtk.Image.new_from_icon_name("document-print-symbolic"))
        brand.append(_label("Print to ChatGPT", "heading"))
        header.pack_start(brand)
        self.indicator = _label("●", "status-dot")
        self.state = _label("Connecting…", "subtle")
        connection = Gtk.Box(spacing=6)
        connection.append(self.indicator)
        connection.append(self.state)
        self.refresh = Gtk.Button(
            icon_name="view-refresh-symbolic",
            css_classes=["flat"],
            tooltip_text="Check ChatGPT connection",
        )
        self.refresh.connect("clicked", self._connect)
        connection.append(self.refresh)
        header.pack_end(connection)
        self.set_titlebar(header)

        content = _column(0)
        self.set_child(content)
        body = Gtk.Box(vexpand=True, homogeneous=True)
        content.append(body)
        body.append(self._preview_panel())
        options = _column(0, hexpand=True)
        body.append(options)
        options.append(self._form())
        self.notice = _label("", "notice")
        self.notice.set_wrap(True)
        self.notice.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self.notice.set_max_width_chars(38)
        self.notice.set_visible(False)
        options.append(self.notice)
        content.append(self._actions())

        self._update()
        self._connect()
        self._worker(lambda: jobs.page_count(job), self._document_ready)

    def _preview_panel(self):
        panel = _column(14, width_request=282, css_classes=["preview"])
        self.picture = Gtk.Picture(can_shrink=True, content_fit=Gtk.ContentFit.CONTAIN)
        self.sheet = Gtk.AspectFrame(obey_child=False, ratio=0.707, vexpand=True)
        self.sheet.set_child(self.picture)
        panel.append(self.sheet)
        nav = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER)
        self.previous = Gtk.Button(
            icon_name="go-previous-symbolic",
            css_classes=["flat"],
            tooltip_text="Previous page",
            sensitive=False,
        )
        self.previous.connect("clicked", lambda _: self._show_page(self.page - 1))
        self.page_label = _label("Loading…")
        self.next = Gtk.Button(
            icon_name="go-next-symbolic",
            css_classes=["flat"],
            tooltip_text="Next page",
            sensitive=False,
        )
        self.next.connect("clicked", lambda _: self._show_page(self.page + 1))
        for component in (self.previous, self.page_label, self.next):
            nav.append(component)
        panel.append(nav)
        return panel

    def _form(self):
        self.form = _column(19, vexpand=True, css_classes=["form"])
        document = _column(4)
        name = _label(self.job.pdf.name, "filename")
        name.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        name.set_max_width_chars(35)
        name.set_tooltip_text(self.job.pdf.name)
        document.append(name)
        self.details = _label("Reading document…", "subtle")
        document.append(self.details)
        self.form.append(document)

        target = _column()
        target.append(_label("Destination", "caption"))
        self.destination = Gtk.DropDown.new_from_strings(self._destinations())
        self.destination.connect("notify::selected", self._selection_changed)
        target.append(self.destination)
        self.link = Gtk.Entry(placeholder_text="https://chatgpt.com/c/…", visible=False)
        self.link.connect("changed", self._update)
        target.append(self.link)
        self.search = Gtk.SearchEntry(
            placeholder_text="Find a Work or Codex conversation", visible=False
        )
        self.search.connect("search-changed", self._search)
        self.search.connect("changed", self._invalidate_search)
        target.append(self.search)
        self.threads = Gtk.DropDown.new_from_strings(["Select a conversation"])
        self.threads.set_visible(False)
        self.threads.connect("notify::selected", self._update)
        target.append(self.threads)
        self.form.append(target)

        output = _column()
        output.append(_label("File format", "caption"))
        formats = Gtk.Box(homogeneous=True, css_classes=["linked", "format"])
        self.pdf = _button("PDF", "folder-documents-symbolic", Gtk.ToggleButton)
        self.png = _button("PNG", "insert-image-symbolic", Gtk.ToggleButton)
        self.png.set_group(self.pdf)
        self.pdf.set_active(True)
        self.png.connect("toggled", self._update)
        formats.append(self.pdf)
        formats.append(self.png)
        output.append(formats)
        self.summary = _label("", "subtle")
        output.append(self.summary)
        self.form.append(output)

        instructions = _column()
        caption = Gtk.Box(spacing=7)
        caption.append(_label("Instructions", "caption"))
        caption.append(_label("Optional", "subtle"))
        instructions.append(caption)
        overlay = Gtk.Overlay(vexpand=True, css_classes=["editor"])
        scroll = Gtk.ScrolledWindow(
            min_content_height=82, hscrollbar_policy=Gtk.PolicyType.NEVER
        )
        self.prompt = Gtk.TextView(
            wrap_mode=Gtk.WrapMode.WORD_CHAR,
            top_margin=10,
            bottom_margin=10,
            left_margin=11,
            right_margin=11,
        )
        self.prompt.set_accessible_role(Gtk.AccessibleRole.TEXT_BOX)
        self.prompt.update_property([Gtk.AccessibleProperty.LABEL], ["Instructions"])
        scroll.set_child(self.prompt)
        overlay.set_child(scroll)
        tip = _label("What should ChatGPT do with this document?", "placeholder")
        tip.set_wrap(True)
        tip.set_valign(Gtk.Align.START)
        tip.set_can_target(False)
        overlay.add_overlay(tip)
        self.prompt.get_buffer().connect(
            "changed", lambda b: tip.set_visible(not b.get_char_count())
        )
        instructions.append(overlay)
        self.form.append(instructions)
        return self.form

    def _actions(self):
        footer = Gtk.Box(spacing=10, css_classes=["actions"])
        self.cancel = Gtk.Button(label="Cancel", css_classes=["flat", "action"])
        self.cancel.connect("clicked", self._cancel)
        footer.append(self.cancel)
        self.keep = Gtk.Button(label="Keep files & close", visible=False)
        self.keep.connect("clicked", self._cancel)
        footer.append(self.keep)
        self.spinner = Gtk.Spinner()
        footer.append(self.spinner)
        self.note = _label("Attach leaves a draft. Send submits it.", "subtle")
        self.note.set_hexpand(True)
        self.note.set_wrap(True)
        footer.append(self.note)
        self.attach = _button("Attach", "mail-attachment-symbolic")
        self.send = _button("Send", "mail-send-symbolic")
        self.send.add_css_class("suggested-action")
        for button in (self.attach, self.send):
            button.add_css_class("action")
            button.connect("clicked", self._submit)
            footer.append(button)
        return footer

    def _worker(self, work, done):
        def run():
            try:
                value = work()
            except RuntimeError as exc:
                GLib.idle_add(resolve, None, str(exc))
            except Exception:
                GLib.idle_add(
                    resolve,
                    None,
                    "The operation failed. Check the file and your ChatGPT connection.",
                )
            else:
                GLib.idle_add(resolve, value, None)

        def resolve(value, error):
            if not self.closed:
                done(value, error)
            return GLib.SOURCE_REMOVE

        threading.Thread(target=run, daemon=True).start()

    def _document_ready(self, pages, error):
        if error:
            self.details.set_label(error)
            self.details.set_wrap(True)
            self.details.set_max_width_chars(36)
            self.page_label.set_label("No preview")
            return
        self.pages = pages
        size = GLib.format_size(self.job.pdf.stat().st_size)
        self.details.set_label(
            f"{pages} {'page' if pages == 1 else 'pages'}  ·  {size}"
        )
        self._show_page(1)
        self._update()

    def _show_page(self, page):
        self.page = page
        self.page_label.set_label(f"{page}  /  {self.pages}")
        self.previous.set_sensitive(False)
        self.next.set_sensitive(False)

        def displayed(data, error):
            self.previous.set_sensitive(page > 1)
            self.next.set_sensitive(page < self.pages)
            if error:
                self._message(error)
                self.picture.set_paintable(None)
                return
            texture = Gdk.Texture.new_from_bytes(GLib.Bytes.new(data))
            self.sheet.set_ratio(texture.get_width() / texture.get_height())
            self.picture.set_paintable(texture)
            self.picture.add_css_class("page")

        self._worker(lambda: jobs.preview(self.job, page), displayed)

    def _destinations(self):
        dot = self.connection.get("dot")
        return [
            f"My Dot · {_short(dot, 25)}" if dot else "My Dot",
            "New ChatGPT conversation",
            "Currently open ChatGPT conversation",
            "ChatGPT conversation link",
            "Existing Work or Codex conversation",
        ]

    def _connect(self, *_):
        self.checking = True
        self.state.set_label("Connecting…")
        self._update()

        def connected(info, error):
            self.checking = False
            self.connection = info or {}
            ready = self.connection.get("ready")
            self.state.set_label("Connected" if ready else "Disconnected")
            self.indicator.set_css_classes(
                ["status-dot", "online" if ready else "subtle"]
            )
            selected = self.destination.get_selected()
            self.destination.get_model().splice(0, 1, self._destinations()[:1])
            self.destination.set_selected(selected)
            self._message(
                error
                or (
                    ""
                    if ready
                    else "Quit ChatGPT, run gpt-printer launch and refresh the connection."
                )
            )
            if selected == 4:
                self._search()
            self._update()

        def check():
            with _status_lock:
                if not self.closed:
                    return self.bridge.status()

        self._worker(check, connected)

    def _message(self, text):
        self.notice.set_label(text)
        self.notice.set_visible(bool(text))

    def _selection_changed(self, *_):
        selected = self.destination.get_selected()
        self.link.set_visible(selected == 3)
        self.search.set_visible(selected == 4)
        self.threads.set_visible(selected == 4)
        if selected == 4:
            self._search()
        self._update()

    def _invalidate_search(self, *_):
        self.query += 1
        self.results = []
        self.threads.set_tooltip_text(None)
        self.threads.set_model(Gtk.StringList.new(["Searching…"]))
        self._update()

    def _search(self, *_):
        self._invalidate_search()
        if self.destination.get_selected() != 4 or not self.connection.get("ready"):
            return
        request = self.query
        text = self.search.get_text()

        def found(results, error):
            if request != self.query or self.destination.get_selected() != 4:
                return
            self.results = results or []
            labels = ["Select a conversation" if results else "No conversations found"]
            for row in self.results:
                title = row.get("title") or row["id"]
                project = row.get("project")
                summary = _short(f"{project} · {title}" if project else title, 28)
                labels.append(f"{summary} · {row['id'][-8:]}")
            self.threads.set_model(Gtk.StringList.new(labels))
            self.threads.set_selected(0)
            self._update()
            if error:
                self._message(error)

        self._worker(lambda: self.bridge.threads(text), found)

    def _target(self):
        choice = self.destination.get_selected()
        if choice == 0 and self.connection.get("dot"):
            return "dot"
        if choice == 1:
            return "new"
        if choice == 2 and self.connection.get("current"):
            return "current"
        if choice == 3:
            text = self.link.get_text().strip()
            return text if CHAT.fullmatch(text) else None
        if choice == 4:
            index = self.threads.get_selected() - 1
            if 0 <= index < len(self.results):
                return "thread:" + self.results[index]["id"]
        return None

    def _update(self, *_):
        self.refresh.set_sensitive(not self.checking and not self.busy)
        self.cancel.set_sensitive(not self.busy)
        self.keep.set_sensitive(not self.busy)
        self.form.set_sensitive(not self.busy)
        self.spinner.set_spinning(self.busy)
        target = self._target()
        if self.destination.get_selected() == 4:
            row = self.results[self.threads.get_selected() - 1] if target else {}
            self.threads.set_tooltip_text(row.get("title"))
        self.note.set_label(
            "Local drafts need these files until sent. They expire at logout."
            if self.destination.get_selected() == 4
            else "Attach leaves a draft. Send submits it."
        )
        active = bool(
            self.pages
            and self.connection.get("ready")
            and target
            and not self.checking
            and not self.busy
        )
        self.send.set_sensitive(active)
        self.attach.set_sensitive(active)
        if self.png.get_active():
            self.summary.set_label("One PNG per printed page at 150 dpi")
        else:
            self.summary.set_label("All printed pages in one PDF")
        if self.connection.get("ready") and not self.busy:
            reason = {
                0: "No active Dot found. Choose a different destination or refresh.",
                2: "Open a ChatGPT conversation and refresh the connection.",
                3: "Use a chat link like https://chatgpt.com/c/…",
            }
            self._message(
                "" if target else reason.get(self.destination.get_selected(), "")
            )

    def _submit(self, button):
        if self.busy or not button.get_sensitive():
            return
        destination = self._target()
        buf = self.prompt.get_buffer()
        prompt = buf.get_text(*buf.get_bounds(), False)
        png = self.png.get_active()
        send = button is self.send
        self.busy = True
        self._update()
        self._message("Preparing files for ChatGPT…")

        def deliver():
            files = jobs.attachments(
                self.job, self.pages, png=png, dot=destination == "dot"
            )
            self.attempted = True
            return self.bridge.deliver(destination, files, prompt, send)

        def delivered(result, error):
            if error:
                self.busy = False
                if self.attempted:
                    self.cancel.set_label("Delete files")
                    self.keep.set_visible(True)
                self._update()
                self._message(error)
                self.present()
                return
            self.job.retain()
            self._finish()

        self._worker(deliver, delivered)

    def _cancel(self, widget):
        if not self.busy and not self.closed:
            if self.attempted and widget is not self.cancel:
                self.job.retain()
            else:
                self.job.discard()
            self._finish()
        return True

    def _finish(self):
        self.closed = True
        self.finished()
        self.destroy()


def install_style():
    provider = Gtk.CssProvider()
    if hasattr(provider, "load_from_string"):
        provider.load_from_string(CSS)
    else:
        provider.load_from_data(CSS.encode())
    Gtk.StyleContext.add_provider_for_display(
        Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )


def present_queue() -> int:
    from . import bridge

    if Gdk.Display.get_default() is None:
        raise RuntimeError("Open a desktop session and run gpt-printer queue.")
    GLib.set_application_name("gpt-printer")
    app = Gtk.Application(flags=Gio.ApplicationFlags.NON_UNIQUE)

    def show_next():
        job = next(jobs.jobs(), None)
        if job:
            Chooser(app, job, bridge, show_next).present()

    app.connect("activate", lambda _: (install_style(), show_next()))
    return app.run([])
