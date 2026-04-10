#! /usr/bin/env python3

import gi
import os
import threading
import sys
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gio", "2.0")
from gi.repository import Gdk, Gtk, Pango, GLib, Gio

from requests import (
    NexusApiError,
    fetch_category_payload,
)

from models import (
    Category,
    Repo,
    add_category,
    add_repo,
    delete_category,
    delete_repo,
    get_categories,
    get_last_selected_repo_id,
    get_repos,
    register_last_selected_repo,
    sync_repo_categories,
    update_category,
    update_repo,
)


class MainWindow(Gtk.ApplicationWindow):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.set_title("Nexus Browser")
        self.set_default_size(800, 600)

        self.repos_cache: list[object] = []
        self.categories_cache: list[object] = []
        self.active_repo_id: str = ""
        self._updating_selection = False
        self.result_columns: list[tuple[str, int]] = [
            ("NAME", 20),
            ("VERSION", 12),
            ("FORMAT", 12),
            ("TYPE", 10),
            ("URL", 42),
            ("SIZE", 10),
            ("EXTRA", 42),
        ]
        self.result_rows: list[dict[str, str]] = []
        self._raw_result_rows: list[dict[str, str]] = []

        self._load_css()
        self._build_ui()
        self.refresh_repos_ui()

    def _run_api_call_async(self, callback, api_func, *args):
        """Run API call in background thread, call callback on completion."""
        def run_in_thread():
            try:
                result = api_func(*args)
                GLib.idle_add(callback, result, None)
            except Exception as exc:
                GLib.idle_add(callback, None, exc)

        thread = threading.Thread(target=run_in_thread, daemon=True)
        thread.start()

    def _load_css(self):
        provider = Gtk.CssProvider()
        provider.load_from_data(
            b"""
            .filters-bar {
                padding: 4px 8px;
                background: #f2f4f6;
                border-bottom: 1px solid #d7dce2;
            }
            .filters-bar label,
            .filters-bar dropdown,
            .filters-bar entry {
                color: #2f343b;
            }
            .filters-bar entry {
                background: #ffffff;
                border: 1px solid #bfc6cf;
                caret-color: #2f343b;
            }
            .filters-bar entry placeholder {
                color: #505a66;
            }
            .source-combo,
            .source-combo button,
            .source-combo label,
            .source-combo box {
                color: #2f343b;
            }
            .repo-select,
            .repo-select button {
                background: #d9ecff;
                color: #2f343b;
            }
            .repo-select label {
                color: #2f343b;
            }
            .apply-button,
            .apply-button button {
                background: #4caf50;
                color: #d8dde3;
                font-weight: 700;
            }
            .apply-button label {
                color: #d8dde3;
                font-weight: 700;
            }
            .delete-button,
            .delete-button button {
                background: #d32f2f;
                color: #ffffff;
            }
            .delete-button label {
                color: #ffffff;
            }
            .result-header {
                background: #dfe4ea;
                font-weight: 600;
            }
            .result-row-even {
                background: #f8f9fb;
            }
            .result-row-odd {
                background: #eceff3;
            }
            .result-line {
                font-family: monospace;
                padding: 2px 8px;
                color: #2f343b;
            }
            .wide-scroll scrollbar slider {
                min-width: 16px;
                min-height: 16px;
                background: #9aa3ad;
                border-radius: 8px;
            }
            .wide-scroll scrollbar {
                min-width: 18px;
                min-height: 18px;
            }
            .wide-scroll scrollbar slider:hover,
            .wide-scroll scrollbar slider:active {
                min-width: 18px;
                min-height: 18px;
                background: #7f8a96;
            }
            .wide-scroll scrollbar.horizontal slider {
                min-height: 16px;
            }
            .wide-scroll scrollbar.vertical slider {
                min-width: 16px;
            }
            .wide-scroll scrollbar.horizontal slider:hover,
            .wide-scroll scrollbar.horizontal slider:active {
                min-height: 18px;
            }
            .wide-scroll scrollbar.vertical slider:hover,
            .wide-scroll scrollbar.vertical slider:active {
                min-width: 18px;
            }
            .wide-scroll scrollbar trough {
                background: #e2e7ec;
            }
            headerbar {
                min-height: 48px;
            }
            headerbar button {
                min-height: 0;
                padding-top: 4px;
                padding-bottom: 4px;
                margin-top: 8px;
                margin-bottom: 8px;
            }
            headerbar combobox {
                margin-top: 8px;
                margin-bottom: 8px;
            }
            """
        )
        display = Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.add_provider_for_display(
                display,
                provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
            )

    def _build_ui(self):
        headerbar = Gtk.HeaderBar()
        self.set_titlebar(headerbar)

        self.add_button = Gtk.Button(label="+Add repo")
        self.add_button.add_css_class("apply-button")
        self.add_button.set_margin_start(5)
        self.add_button.connect("clicked", self.on_add_repo_clicked)
        headerbar.pack_start(self.add_button)

        title_label = Gtk.Label(label="Nexus Browser")
        title_label.set_margin_start(20)
        title_label.set_margin_end(20)
        headerbar.set_title_widget(title_label)

        actions_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        headerbar.pack_end(actions_box)

        self.repo_dropdown = Gtk.ComboBoxText()
        self.repo_dropdown.add_css_class("repo-select")
        self.repo_dropdown.connect("changed", self.on_repo_selected_changed)
        actions_box.append(self.repo_dropdown)

        self.edit_button = Gtk.Button(label="Edit")
        self.edit_button.connect("clicked", self.on_edit_repo_clicked)
        actions_box.append(self.edit_button)

        self.delete_button = Gtk.Button(label="Delete")
        self.delete_button.add_css_class("delete-button")
        self.delete_button.connect("clicked", self.on_delete_repo_clicked)
        actions_box.append(self.delete_button)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

        filters_zone = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        filters_zone.add_css_class("filters-bar")
        filters_zone.set_hexpand(True)
        filters_zone.set_vexpand(False)

        filters_label = Gtk.Label(label="Filters:")
        filters_zone.append(filters_label)

        self.filters_entry = Gtk.Entry()
        self.filters_entry.set_placeholder_text("contains…")
        self.filters_entry.set_hexpand(True)
        self.filters_entry.connect("changed", self.on_filters_changed)
        self.filters_entry.connect("activate", self.on_local_filter_apply_clicked)
        filters_zone.append(self.filters_entry)

        self.filter_column_combo = Gtk.ComboBoxText()
        self.filter_column_combo.add_css_class("source-combo")
        for col in ("ANY", "NAME", "VERSION", "FORMAT", "TYPE", "URL", "SIZE", "EXTRA"):
            self.filter_column_combo.append_text(col)
        self.filter_column_combo.set_active(1)  # NAME by default
        filters_zone.append(self.filter_column_combo)

        self.filters_local_apply_button = Gtk.Button(label="Apply")
        self.filters_local_apply_button.add_css_class("apply-button")
        self.filters_local_apply_button.connect("clicked", self.on_local_filter_apply_clicked)
        filters_zone.append(self.filters_local_apply_button)

        self.filters_source = Gtk.ComboBoxText()
        self.filters_source.add_css_class("source-combo")
        self.filters_source.set_sensitive(False)
        filters_zone.append(self.filters_source)

        self.filters_apply_button = Gtk.Button(label="Call")
        self.filters_apply_button.add_css_class("apply-button")
        self.filters_apply_button.connect("clicked", self.on_filters_apply_clicked)
        filters_zone.append(self.filters_apply_button)

        results_zone = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        results_zone.set_hexpand(True)
        results_zone.set_vexpand(True)

        self.results_scroller = Gtk.ScrolledWindow()
        self.results_scroller.add_css_class("wide-scroll")
        self.results_scroller.set_hexpand(True)
        self.results_scroller.set_vexpand(True)
        self.results_scroller.set_overlay_scrolling(False)
        self.results_scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        self.results_rows_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.results_rows_box.set_hexpand(False)
        self.results_rows_box.set_vexpand(True)
        self.results_scroller.set_child(self.results_rows_box)
        results_zone.append(self.results_scroller)

        body.append(filters_zone)
        body.append(results_zone)
        self.set_child(body)

    def _fit_column(self, value: str, width: int) -> str:
        compact = value.replace("\n", " ").replace("\t", " ")
        if len(compact) > width:
            return compact
        return compact.ljust(width)

    def _build_line_text(self, row: dict[str, str], columns: list[tuple[str, int]] | None = None) -> str:
        if columns is None:
            columns = self._effective_columns()
        return "  ".join([
            self._fit_column(row.get(column, ""), width)
            for column, width in columns
        ])

    def _build_header_text(self, columns: list[tuple[str, int]] | None = None) -> str:
        if columns is None:
            columns = self._effective_columns()
        return "  ".join([
            self._fit_column(column, width)
            for column, width in columns
        ])

    def _effective_columns(self) -> list[tuple[str, int]]:
        """Compute display widths so every row stays vertically aligned."""
        columns = list(self.result_columns)
        widths = {name: base_width for name, base_width in columns}

        for row in self.result_rows:
            if "__message__" in row:
                continue
            for name, _base_width in columns:
                value = str(row.get(name, "")).replace("\n", " ").replace("\t", " ")
                if len(value) > widths[name]:
                    widths[name] = len(value)

        return [(name, widths[name]) for name, _ in columns]

    def _message_row(self, message: str) -> dict[str, str]:
        return {"__message__": message}

    def _repository_row(self, data: dict) -> dict[str, str]:
        attrs = data.get("attributes", {}) if isinstance(data.get("attributes", {}), dict) else {}
        proxy = attrs.get("proxy", {}) if isinstance(attrs.get("proxy", {}), dict) else {}
        group = attrs.get("group", {}) if isinstance(attrs.get("group", {}), dict) else {}

        extra_bits = []
        remote_url = proxy.get("remoteUrl")
        if remote_url:
            extra_bits.append(f"remote={remote_url}")

        member_names = group.get("memberNames")
        if isinstance(member_names, list) and member_names:
            extra_bits.append(f"members={','.join(str(name) for name in member_names)}")

        if not extra_bits and attrs:
            extra_bits.append(str(attrs))

        return {
            "NAME": str(data.get("name", "")),
            "VERSION": "",
            "FORMAT": str(data.get("format", "")),
            "TYPE": str(data.get("type", "")),
            "URL": str(data.get("url", "")),
            "SIZE": str(data.get("size", "")),
            "EXTRA": " | ".join(extra_bits),
        }

    def _helm_chart_row(self, item: dict[str, object], repository_name: str) -> dict[str, str]:
        assets = item.get("assets", []) if isinstance(item.get("assets", []), list) else []
        first_asset = assets[0] if assets and isinstance(assets[0], dict) else {}

        version = str(item.get("version", ""))
        chart_name = str(item.get("name", ""))
        url = str(first_asset.get("downloadUrl", item.get("downloadUrl", "")))

        file_size = first_asset.get("fileSize")
        if isinstance(file_size, int):
            size_text = str(file_size)
        else:
            size_text = str(item.get("size", ""))

        item_repository = str(item.get("repository", ""))
        extra_repo = item_repository if item_repository else repository_name
        extra_bits = [f"repo={extra_repo}"]
        last_modified = item.get("lastModified", "")
        if last_modified:
            extra_bits.append(f"modified={last_modified}")

        return {
            "NAME": chart_name,
            "VERSION": version,
            "FORMAT": "helm",
            "TYPE": "chart",
            "URL": url,
            "SIZE": size_text,
            "EXTRA": " | ".join(extra_bits),
        }

    def _normalize_helm_rows(self, items: list[dict[str, object]], repository_name: str) -> list[dict[str, str]]:
        rows: list[dict[str, str]] = []
        for item in items:
            rows.append(self._helm_chart_row(item, repository_name))
        return rows

    def _normalize_rows(self, api_data: object) -> list[dict[str, str]]:
        if isinstance(api_data, dict):
            return [self._repository_row(api_data)]

        if isinstance(api_data, list):
            rows = []
            for item in api_data:
                if isinstance(item, dict):
                    rows.append(self._repository_row(item))
            return rows

        return []

    def _clear_results_rows(self):
        child = self.results_rows_box.get_first_child()
        while child is not None:
            next_child = child.get_next_sibling()
            self.results_rows_box.remove(child)
            child = next_child

    def _append_result_row(self, text: str, css_class: str):
        row_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        row_box.add_css_class(css_class)
        row_box.set_hexpand(False)
        row_box.set_vexpand(False)

        line = Gtk.Label(label=text)
        line.add_css_class("result-line")
        line.set_xalign(0)
        line.set_wrap(False)
        line.set_ellipsize(Pango.EllipsizeMode.NONE)
        line.set_selectable(True)
        line.set_focusable(False)
        line.set_width_chars(190)

        row_box.append(line)
        self.results_rows_box.append(row_box)

    def _append_message_row(self, message: str, css_class: str):
        row_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        row_box.add_css_class(css_class)
        row_box.set_hexpand(True)
        row_box.set_vexpand(False)

        line = Gtk.Label(label=message)
        line.add_css_class("result-line")
        line.set_xalign(0)
        line.set_wrap(True)
        line.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        line.set_selectable(True)
        line.set_focusable(False)
        line.set_hexpand(True)

        row_box.append(line)
        self.results_rows_box.append(row_box)

    def refresh_results_view(self):
        self._clear_results_rows()
        columns = self._effective_columns()
        self._append_result_row(self._build_header_text(columns), "result-header")

        if not self.result_rows:
            self._append_message_row("Press Apply to load data.", "result-row-even")
            return

        for index, row in enumerate(self.result_rows):
            css_class = "result-row-even" if index % 2 == 0 else "result-row-odd"
            if "__message__" in row:
                self._append_message_row(str(row.get("__message__", "")), css_class)
            else:
                self._append_result_row(self._build_line_text(row, columns), css_class)

    def _apply_selection_by_index(self, index: int, persist: bool):
        if index < 0 or index >= len(self.repos_cache):
            self.active_repo_id = ""
            return

        repo = self.repos_cache[index]
        repo_id = self._repo_field(repo, "_id", "")
        repo_name = self._repo_field(repo, "name", "")
        self.active_repo_id = repo_id
        if persist:
            register_last_selected_repo(repo_id, repo_name)

    def _repo_field(self, repo_obj: object, field: str, default: str = "") -> str:
        if hasattr(repo_obj, field):
            value = getattr(repo_obj, field)
            return value if isinstance(value, str) else str(value)
        if hasattr(repo_obj, "data") and isinstance(repo_obj.data, dict):
            value = repo_obj.data.get(field, default)
            return value if isinstance(value, str) else str(value)
        return default

    def _update_action_buttons(self):
        has_selection = self.get_active_repo() is not None
        self.edit_button.set_sensitive(has_selection)
        self.delete_button.set_sensitive(has_selection)

    def get_active_category(self) -> object | None:
        selected_index = self.filters_source.get_active()
        if selected_index < 0 or selected_index >= len(self.categories_cache):
            return None
        return self.categories_cache[selected_index]

    def refresh_categories_ui(self, preferred_category_id: str | None = None):
        if not self.active_repo_id:
            self.categories_cache = []
            self.filters_source.remove_all()
            self.filters_source.set_active(-1)
            self.filters_source.set_sensitive(False)
            return

        self.categories_cache = list(get_categories(self.active_repo_id))
        self.filters_source.remove_all()
        for category in self.categories_cache:
            self.filters_source.append_text(self._repo_field(category, "name", ""))

        if not self.categories_cache:
            self.filters_source.set_active(-1)
            self.filters_source.set_sensitive(False)
            return

        target_index = 0
        if preferred_category_id:
            for index, category in enumerate(self.categories_cache):
                if self._repo_field(category, "_id", "") == preferred_category_id:
                    target_index = index
                    break

        self.filters_source.set_sensitive(True)
        self.filters_source.set_active(target_index)

    def _set_default_results_message(self):
        if not self.active_repo_id:
            self.result_rows = [self._message_row("No repository configured.")]
        elif not self.categories_cache:
            self.result_rows = [self._message_row("No category configured for this repository.")]
        else:
            self.result_rows = [self._message_row("Press Call to query the selected category URL.")]

    def get_active_repo(self) -> object | None:
        if not self.active_repo_id:
            return None

        for repo in self.repos_cache:
            if self._repo_field(repo, "_id", "") == self.active_repo_id:
                return repo
        return None

    def refresh_repos_ui(self, preferred_repo_id: str | None = None, preferred_category_id: str | None = None):
        self.repos_cache = list(get_repos())
        names = [self._repo_field(repo, "name", "") for repo in self.repos_cache]

        self._updating_selection = True
        self.repo_dropdown.remove_all()
        for name in names:
            self.repo_dropdown.append_text(name)

        if not self.repos_cache:
            self.repo_dropdown.set_active(-1)
            self.active_repo_id = ""
            self.refresh_categories_ui()
            self._set_default_results_message()
            self._updating_selection = False
            self._update_action_buttons()
            self.refresh_results_view()
            return

        target_repo_id = preferred_repo_id or get_last_selected_repo_id()
        target_index = 0
        if target_repo_id:
            for index, repo in enumerate(self.repos_cache):
                if self._repo_field(repo, "_id", "") == target_repo_id:
                    target_index = index
                    break

        self.repo_dropdown.set_active(target_index)
        self._apply_selection_by_index(target_index, persist=True)
        self.refresh_categories_ui(preferred_category_id=preferred_category_id)
        self._set_default_results_message()
        self._updating_selection = False
        self._update_action_buttons()
        self.refresh_results_view()

    def on_filters_changed(self, _entry):
        return

    def _fetch_filtered_data(self, repo_id: str, category_name: str, category_url: str):
        """Fetch complete category data from its URL. Called in background thread."""
        payload = fetch_category_payload(repo_id, category_name, category_url)
        kind = payload.get("kind")

        if kind == "helm":
            items = payload.get("items", [])
            label = str(payload.get("label", category_name))
            return self._normalize_helm_rows(items if isinstance(items, list) else [], label)

        if kind == "repositories":
            return self._normalize_rows(payload.get("items"))

        raise NexusApiError(f"Unsupported category payload kind: {kind}")

    def _on_api_call_complete(self, result, error):
        """Callback when async API call completes."""
        if error is not None:
            self._raw_result_rows = [self._message_row(str(error))]
        elif result is not None:
            self._raw_result_rows = result if result else [self._message_row("No results")]
        else:
            self._raw_result_rows = [self._message_row("No results")]
        self._apply_local_filter()
        return False  # Don't re-invoke this callback

    def _apply_local_filter(self):
        """Filter _raw_result_rows by the selected column and refresh the view."""
        query = self.filters_entry.get_text().strip().lower()
        column = self.filter_column_combo.get_active_text() or "NAME"

        if not query:
            self.result_rows = list(self._raw_result_rows)
        elif column == "ANY":
            col_names = [name for name, _ in self.result_columns]
            self.result_rows = [
                row for row in self._raw_result_rows
                if "__message__" in row
                or any(query in row.get(col, "").lower() for col in col_names)
            ]
        else:
            self.result_rows = [
                row for row in self._raw_result_rows
                if "__message__" in row or query in row.get(column, "").lower()
            ]
        self.refresh_results_view()

    def on_local_filter_apply_clicked(self, _button):
        self._apply_local_filter()

    def on_filters_apply_clicked(self, _button):
        if not self.active_repo_id:
            self.result_rows = [self._message_row("Select a repository first.")]
            self.refresh_results_view()
            return

        active_category = self.get_active_category()
        if active_category is None:
            self.result_rows = [self._message_row("Select or create a category first.")]
            self.refresh_results_view()
            return

        category_name = self._repo_field(active_category, "name", "")
        category_url = self._repo_field(active_category, "url", "")

        # Show loading indicator immediately
        self._raw_result_rows = []
        self.result_rows = [self._message_row("🔄 Loading...")]
        self.refresh_results_view()

        # Run API call in background
        self._run_api_call_async(
            self._on_api_call_complete,
            self._fetch_filtered_data,
            self.active_repo_id,
            category_name,
            category_url,
        )

    def _open_repo_dialog(self, title: str, initial_repo: object | None, on_submit):
        dialog = Gtk.Dialog(title=title, transient_for=self, modal=True)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Save", Gtk.ResponseType.OK)

        content = dialog.get_content_area()
        grid = Gtk.Grid(
            column_spacing=12,
            row_spacing=8,
            margin_top=12,
            margin_bottom=12,
            margin_start=12,
            margin_end=12,
        )
        content.append(grid)

        field_specs = [
            ("name", "Name", False),
            ("username", "Username", False),
            ("password", "Password", False),
            ("push_url", "Push URL", False),
            ("pull_url", "Pull URL", False),
            ("description", "Description", False),
        ]

        entries = {}
        for row, (field, label_text, is_password) in enumerate(field_specs):
            label = Gtk.Label(label=label_text)
            label.set_halign(Gtk.Align.START)
            entry = Gtk.Entry()
            if is_password:
                entry.set_visibility(False)

            if initial_repo is not None:
                entry.set_text(self._repo_field(initial_repo, field, ""))

            grid.attach(label, 0, row, 1, 1)
            grid.attach(entry, 1, row, 1, 1)
            entries[field] = entry

        error_label = Gtk.Label()
        error_label.set_halign(Gtk.Align.START)
        content.append(error_label)

        categories_header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        categories_label = Gtk.Label(label="Categories")
        categories_label.set_halign(Gtk.Align.START)
        categories_header.append(categories_label)

        add_category_button = Gtk.Button(label="+ category")
        add_category_button.add_css_class("apply-button")
        categories_header.append(add_category_button)
        content.append(categories_header)

        categories_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        content.append(categories_box)

        category_rows: list[dict[str, object]] = []
        existing_categories = []
        if initial_repo is not None:
            initial_repo_id = self._repo_field(initial_repo, "_id", "")
            existing_categories = list(get_categories(initial_repo_id))

        def remove_category_row(row_state: dict[str, object]):
            row_box = row_state.get("box")
            if isinstance(row_box, Gtk.Box):
                categories_box.remove(row_box)
            if row_state in category_rows:
                category_rows.remove(row_state)

        def add_category_row(initial_category: object | None = None):
            row_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)

            name_entry = Gtk.Entry()
            name_entry.set_placeholder_text("category name")
            name_entry.set_width_chars(16)

            url_entry = Gtk.Entry()
            url_entry.set_placeholder_text("category url")
            url_entry.set_hexpand(True)

            if initial_category is not None:
                name_entry.set_text(self._repo_field(initial_category, "name", ""))
                url_entry.set_text(self._repo_field(initial_category, "url", ""))

            row_state: dict[str, object] = {
                "id": self._repo_field(initial_category, "_id", "") if initial_category is not None else "",
                "box": row_box,
                "name_entry": name_entry,
                "url_entry": url_entry,
            }

            delete_category_button = Gtk.Button(label="X")
            delete_category_button.add_css_class("delete-button")
            delete_category_button.connect("clicked", lambda _button, state=row_state: remove_category_row(state))

            row_box.append(name_entry)
            row_box.append(url_entry)
            row_box.append(delete_category_button)

            categories_box.append(row_box)
            category_rows.append(row_state)

        add_category_button.connect("clicked", lambda _button: add_category_row())

        for category in existing_categories:
            add_category_row(category)

        def on_response(dialog_widget, response_id):
            if response_id == Gtk.ResponseType.OK:
                error_label.set_text("")
                values = {
                    key: entries[key].get_text().strip()
                    for key, _, _ in field_specs
                }

                category_values: list[dict[str, str]] = []
                seen_category_names: set[str] = set()
                for row_state in category_rows:
                    name_entry = row_state["name_entry"]
                    url_entry = row_state["url_entry"]
                    if not isinstance(name_entry, Gtk.Entry) or not isinstance(url_entry, Gtk.Entry):
                        continue

                    name = name_entry.get_text().strip()
                    url = url_entry.get_text().strip()

                    if not name and not url:
                        continue
                    if not name or not url:
                        error_label.set_text("Each category requires a name and a URL.")
                        return

                    normalized_name = name.lower()
                    if normalized_name in seen_category_names:
                        error_label.set_text("Category names must be unique for a repository.")
                        return
                    seen_category_names.add(normalized_name)

                    category_values.append(
                        {
                            "id": str(row_state.get("id", "")),
                            "name": name,
                            "url": url,
                        }
                    )

                on_submit(values, category_values, initial_repo)
            dialog_widget.destroy()

        dialog.connect("response", on_response)
        dialog.present()

    def on_add_repo_clicked(self, _button):
        self._open_repo_dialog("Add Repository", None, self._handle_add_repo)

    def _handle_add_repo(self, values: dict[str, str], category_values: list[dict[str, str]], _initial_repo: object | None):
        created_repo = add_repo(Repo(**values))
        preferred_category_id: str | None = None
        for category_value in category_values:
            created_category = add_category(
                Category(
                    name=category_value["name"],
                    url=category_value["url"],
                    repo_id=created_repo._id,
                )
            )
            if preferred_category_id is None:
                preferred_category_id = created_category._id
        sync_repo_categories(created_repo._id)
        self.refresh_repos_ui(preferred_repo_id=created_repo._id, preferred_category_id=preferred_category_id)

    def on_edit_repo_clicked(self, _button):
        active_repo = self.get_active_repo()
        if active_repo is None:
            return
        self._open_repo_dialog("Edit Repository", active_repo, self._handle_edit_repo)

    def _handle_edit_repo(self, values: dict[str, str], category_values: list[dict[str, str]], initial_repo: object | None):
        if initial_repo is None:
            return

        updated_repo = Repo(**values)
        initial_repo_id = self._repo_field(initial_repo, "_id", "")
        updated_repo._id = initial_repo_id
        updated_repo.categories_ids = list(getattr(initial_repo, "categories_ids", []))
        update_repo(initial_repo_id, updated_repo)

        existing_categories = list(get_categories(initial_repo_id))
        existing_categories_by_id = {
            self._repo_field(category, "_id", ""): category
            for category in existing_categories
        }

        kept_category_ids: list[str] = []
        preferred_category_id: str | None = None
        for category_value in category_values:
            category_id = category_value.get("id", "")
            if category_id and category_id in existing_categories_by_id:
                updated_category = Category(
                    name=category_value["name"],
                    url=category_value["url"],
                    repo_id=initial_repo_id,
                )
                update_category(category_id, updated_category)
                kept_category_ids.append(category_id)
                if preferred_category_id is None:
                    preferred_category_id = category_id
            else:
                created_category = add_category(
                    Category(
                        name=category_value["name"],
                        url=category_value["url"],
                        repo_id=initial_repo_id,
                    )
                )
                kept_category_ids.append(created_category._id)
                if preferred_category_id is None:
                    preferred_category_id = created_category._id

        for existing_category in existing_categories:
            existing_category_id = self._repo_field(existing_category, "_id", "")
            if existing_category_id not in kept_category_ids:
                delete_category(existing_category_id)

        sync_repo_categories(initial_repo_id)
        self.refresh_repos_ui(preferred_repo_id=initial_repo_id, preferred_category_id=preferred_category_id)

    def on_delete_repo_clicked(self, _button):
        active_repo = self.get_active_repo()
        if active_repo is None:
            return

        dialog = Gtk.Dialog(title="Delete Repository", transient_for=self, modal=True)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Delete", Gtk.ResponseType.OK)

        content = dialog.get_content_area()
        content.append(
            Gtk.Label(
                label=f"Delete repository '{self._repo_field(active_repo, 'name', '')}'?"
            )
        )

        def on_response(dialog_widget, response_id):
            if response_id == Gtk.ResponseType.OK:
                delete_repo(self._repo_field(active_repo, "_id", ""))
                self.refresh_repos_ui()
            dialog_widget.destroy()

        dialog.connect("response", on_response)
        dialog.present()

    def on_repo_selected_changed(self, dropdown):
        if self._updating_selection:
            return

        selected_index = dropdown.get_active()
        if selected_index < 0:
            self.active_repo_id = ""
            self.refresh_categories_ui()
            self._set_default_results_message()
            self._update_action_buttons()
            self.refresh_results_view()
            return

        self._apply_selection_by_index(selected_index, persist=True)
        self.refresh_categories_ui()
        self._set_default_results_message()
        self._update_action_buttons()
        self.refresh_results_view()


class NexusApp(Gtk.Application):
    def __init__(self):
        super().__init__(
            application_id="com.nexus.browser",
            flags=Gio.ApplicationFlags.NON_UNIQUE,
        )
        self.connect("activate", self._on_activate)

    def _on_activate(self, _app):
        try:
            _icons_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons")
            _display = Gdk.Display.get_default()
            if _display is not None:
                Gtk.IconTheme.get_for_display(_display).add_search_path(_icons_dir)
            win = MainWindow(application=self)
            win.set_icon_name("com.nexus.browser")
            win.present()
        except Exception as exc:
            print(f"Error: {exc}", flush=True)
            import traceback
            traceback.print_exc()


if __name__ == "__main__":
    try:
        app = NexusApp()
        exit_code = app.run(sys.argv)  # Pass sys.argv so GTK handles it properly
        sys.exit(exit_code)
    except Exception as e:
        print(f"Error: {e}", flush=True)
        import traceback
        traceback.print_exc()
        sys.exit(1)
