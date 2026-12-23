from typing import Any, Dict, List

import traceback

from java import dynamic_proxy, jclass
from java.lang import Runnable

from android.os import Handler, Looper
from android.view import View
from android_utils import OnClickListener

from org.telegram.messenger import ApplicationLoader
from org.telegram.ui import DialogsActivity, RightSlidingDialogContainer
from org.telegram.ui.ActionBar import ActionBar

from base_plugin import BasePlugin, MenuItemData, MenuItemType, MethodHook
from client_utils import get_last_fragment, get_messages_storage
from hook_utils import get_private_field
from ui.bulletin import BulletinHelper
from ui.settings import Header, Text, Divider, Switch

__id__ = "read_all"
__name__ = "Read All"
__description__ = "Добавляет кнопку «Прочитать всё»: по нажатию все сообщения помечаются как прочитанные."
__author__ = "@itNotMax - @MaxExteraPlugins"
__version__ = "1.10.7"
__icon__ = "MaxExteraPluginsStickers/0"
__min_version__ = "12.10.6"
__app_version__ = ">=12.1.1"

ITEM_ID = 228
ACTIONBAR_KEY = "show_in_actionbar"
DRAWER_KEY = "show_in_drawer"
SCAN_DELAYS = [300, 1000, 2500, 5000]


def _log_err(plugin_ref, tag):
    try:
        plugin_ref.log(tag + ": " + traceback.format_exc())
    except Exception:
        pass


def _is_dialogs_activity(obj):
    try:
        return obj is not None and obj.getClass().getName() == "org.telegram.ui.DialogsActivity"
    except Exception:
        return False


def _get_dialogs_fragment():
    try:
        from org.telegram.ui import LaunchActivity
        f = LaunchActivity.getLastFragmentIncludeMainTabs()
        if f is not None:
            return f
    except Exception:
        pass
    return get_last_fragment()


class _FnRunnable(dynamic_proxy(Runnable)):
    def __init__(self, fn):
        super().__init__()
        self._fn = fn

    def run(self):
        try:
            self._fn()
        except Exception:
            pass


_MAIN_HANDLER = None


class ReadAllIconHook(MethodHook):
    def __init__(self, plugin):
        self._plugin = plugin

    def after_hooked_method(self, param):
        try:
            if self._plugin.get_setting(ACTIONBAR_KEY, False):
                self._plugin._post_delayed(lambda: self._plugin._try_inject_fragment(param.thisObject), 150)
        except Exception:
            pass


class ResumeHook(MethodHook):
    def __init__(self, plugin):
        self._plugin = plugin

    def after_hooked_method(self, param):
        try:
            if self._plugin.get_setting(ACTIONBAR_KEY, False):
                self._plugin._try_inject_fragment(param.thisObject)
        except Exception:
            pass


class CreateMenuHook(MethodHook):
    def __init__(self, plugin):
        self._plugin = plugin

    def after_hooked_method(self, param):
        try:
            if not self._plugin.get_setting(ACTIONBAR_KEY, False):
                return
            bar = param.thisObject
            pf = get_private_field(bar, "parentFragment")
            if pf is not None and self._plugin._is_main_dialogs(pf):
                self._plugin._inject_into_menu(param.getResult())
        except Exception:
            pass


class PresentHook(MethodHook):
    def __init__(self, plugin):
        self._plugin = plugin

    def after_hooked_method(self, param):
        try:
            self._plugin._on_panel_opened(param.thisObject)
        except Exception:
            pass


def _find_declared_method(cls, name):
    try:
        methods = cls.getDeclaredMethods()
        for i in range(len(methods)):
            if methods[i].getName() == name:
                return methods[i]
    except Exception:
        pass
    return None



# ============================================================
# MaxExteraPlugins Shared Author & Channel Subscription Module
# ============================================================
class AuthorChannelHelper:
    CONFIG_URL = "https://raw.githubusercontent.com/MaxExteraPlugins/config/main/links.json"
    GLOBAL_PREFS_NAME = "max_extera_plugins_global"
    HINT_TAG = "mep_sub_hint_cell"

    DEFAULT_LINKS = {
        "channel_username": "MaxExteraPlugins",
        "channel_url": "https://t.me/MaxExteraPlugins",
        "header": {"ru": "MaxExteraPlugins", "en": "MaxExteraPlugins"},
        "buttons": [
            {"title": {"ru": "Канал автора", "en": "Author's Channel"}, "icon": "msg_channel", "url": "https://t.me/MaxExteraPlugins"},
            {"title": {"ru": "Сообщить о баге", "en": "Report a bug"}, "icon": "msg_help", "url": "https://t.me/MaxExteraBot"}
        ]
    }

    _TEXTS = {
        "hint_title": {"ru": "MaxExteraPlugins", "en": "MaxExteraPlugins"},
        "hint_subtitle": {
            "ru": "Вы используете наши плагины — будем рады подписке!",
            "en": "You use our plugins — we'd appreciate your subscription!"
        },
        "settings_channel": {"ru": "Канал автора", "en": "Author's Channel"},
        "settings_bug_report": {"ru": "Сообщить о баге", "en": "Report a bug"}
    }

    @classmethod
    def is_ru(cls) -> bool:
        try:
            from org.telegram.messenger import LocaleController
            lang = str(LocaleController.getInstance().getCurrentLocale().getLanguage() or "").lower()
            return lang in ("ru", "be", "uk", "kk")
        except Exception:
            return True

    @classmethod
    def tr(cls, key: str) -> str:
        entry = cls._TEXTS.get(key, {})
        return entry.get("ru" if cls.is_ru() else "en", entry.get("en", key))

    def __init__(self, plugin, icon_sticker=None):
        self.plugin = plugin
        self.icon_sticker = icon_sticker or getattr(plugin, "__icon__", "MaxExteraPluginsStickers/1")
        self._stopped = False
        self._not_sub_verified = False
        self._recheck_on_resume = False
        self._dialogs_hooks = []

    def _get_global_prefs(self):
        try:
            from org.telegram.messenger import ApplicationLoader
            ctx = ApplicationLoader.applicationContext
            if ctx is not None:
                return ctx.getSharedPreferences(self.GLOBAL_PREFS_NAME, 0)
        except Exception:
            pass
        return None

    def _get_g_bool(self, key: str, default: bool = False) -> bool:
        try:
            prefs = self._get_global_prefs()
            if prefs is not None:
                return bool(prefs.getBoolean(key, default))
        except Exception:
            pass
        return default

    def _set_g_bool(self, key: str, val: bool):
        try:
            prefs = self._get_global_prefs()
            if prefs is not None:
                prefs.edit().putBoolean(key, bool(val)).apply()
        except Exception:
            pass

    def _get_g_long(self, key: str, default: int = 0) -> int:
        try:
            prefs = self._get_global_prefs()
            if prefs is not None:
                return int(prefs.getLong(key, int(default)))
        except Exception:
            pass
        return int(default)

    def _set_g_long(self, key: str, val: int):
        try:
            prefs = self._get_global_prefs()
            if prefs is not None:
                prefs.edit().putLong(key, int(val)).apply()
        except Exception:
            pass

    def _get_g_str(self, key: str, default=None):
        try:
            prefs = self._get_global_prefs()
            if prefs is not None:
                return prefs.getString(key, default)
        except Exception:
            pass
        return default

    def _set_g_str(self, key: str, val: str):
        try:
            prefs = self._get_global_prefs()
            if prefs is not None:
                prefs.edit().putString(key, str(val)).apply()
        except Exception:
            pass

    def _is_globally_dismissed(self) -> bool:
        if self._get_g_bool("sub_card_dismissed", False):
            return True
        try:
            if bool(self.plugin.get_setting("never_show_sub_prompt", False)):
                self._set_g_bool("sub_card_dismissed", True)
                return True
        except Exception:
            pass
        return False

    def _is_globally_subscribed(self) -> bool:
        if self._get_g_bool("sub_was_subscribed", False):
            return True
        try:
            if bool(self.plugin.get_setting("was_subscribed", False)):
                self._set_g_bool("sub_was_subscribed", True)
                return True
        except Exception:
            pass
        return False

    def on_load(self):
        self._stopped = False
        self._not_sub_verified = False
        self._recheck_on_resume = False
        self._load_remote_links_async()
        if not self._is_globally_dismissed() and not self._is_globally_subscribed():
            self._install_dialogs_hooks()
            self._check_initial_subscription_flow()

    def on_event(self, event_type):
        try:
            if self._stopped or not self._recheck_on_resume:
                return
            if self._is_globally_dismissed() or self._is_globally_subscribed():
                self._recheck_on_resume = False
                self._hide_hint_now()
                return
            name = str(event_type).upper()
            if name.endswith("START") or name.endswith("RESUME"):
                self._recheck_on_resume = False
                def _bg_check():
                    try:
                        if self._stopped:
                            return
                        if self.is_subscribed():
                            self._set_g_bool("sub_was_subscribed", True)
                            try:
                                self.plugin.set_setting("was_subscribed", True)
                            except Exception:
                                pass
                            self._not_sub_verified = False
                            self._hide_hint_now()
                    except Exception:
                        pass
                from client_utils import run_on_queue, EXTERNAL_NETWORK_QUEUE
                run_on_queue(_bg_check, EXTERNAL_NETWORK_QUEUE)
        except Exception:
            pass

    def on_unload(self):
        self._stopped = True
        self._unhook_dialogs()

    def is_allowed(self) -> bool:
        return True

    def _get_links(self) -> dict:
        import json
        raw = self._get_g_str("remote_links_cache", None)
        if not raw:
            raw = self.plugin.get_setting("remote_links_cache", None)
        if raw:
            try:
                data = json.loads(str(raw))
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
        return self.DEFAULT_LINKS

    def _load_remote_links_async(self):
        def worker():
            try:
                if self._stopped:
                    return
                import time, urllib.request, json
                now = int(time.time())
                last_ts = self._get_g_long("remote_links_cache_ts", 0)
                if not last_ts:
                    last_ts = int(self.plugin.get_setting("remote_links_cache_ts", 0) or 0)
                cached = self._get_g_str("remote_links_cache", None) or self.plugin.get_setting("remote_links_cache", None)
                if now - last_ts < 21600 and cached:
                    cid = self._get_g_long("resolved_channel_id", 0) or int(self.plugin.get_setting("resolved_channel_id", 0) or 0)
                    if not cid:
                        links = self._get_links()
                        self._resolve_channel_in_telegram(links.get("channel_username", "MaxExteraPlugins"))
                    return
                req = urllib.request.Request(self.CONFIG_URL, headers={"User-Agent": "MaxExteraPlugins"})
                with urllib.request.urlopen(req, timeout=4) as resp:
                    if resp.status == 200 and not self._stopped:
                        data = json.loads(resp.read().decode("utf-8"))
                        if isinstance(data, dict):
                            raw_str = json.dumps(data)
                            self._set_g_str("remote_links_cache", raw_str)
                            self._set_g_long("remote_links_cache_ts", now)
                            try:
                                self.plugin.set_setting("remote_links_cache", raw_str)
                                self.plugin.set_setting("remote_links_cache_ts", now)
                            except Exception:
                                pass
                            self._resolve_channel_in_telegram(data.get("channel_username", "MaxExteraPlugins"))
            except Exception:
                pass
        from client_utils import run_on_queue, EXTERNAL_NETWORK_QUEUE
        run_on_queue(worker, EXTERNAL_NETWORK_QUEUE)

    def _open_url(self, url: str, view=None):
        try:
            from org.telegram.messenger.browser import Browser
            from org.telegram.messenger import ApplicationLoader
            from client_utils import get_last_fragment
            ctx = None
            if view is not None:
                ctx = view.getContext()
            if ctx is None:
                frag = get_last_fragment()
                if frag is not None:
                    ctx = frag.getParentActivity()
            if ctx is None:
                ctx = ApplicationLoader.applicationContext
            Browser.openUrl(ctx, url)
        except Exception:
            pass

    def _resolve_channel_in_telegram(self, username: str):
        try:
            from org.telegram.messenger import UserConfig, MessagesController
            from org.telegram.tgnet import TLRPC, ConnectionsManager
            from client_utils import RequestCallback
            clean_user = str(username or "").lstrip("@")
            if not clean_user:
                return
            acc = int(UserConfig.selectedAccount)
            mc = MessagesController.getInstance(acc)
            if not mc:
                return
            req = TLRPC.TL_contacts_resolveUsername()
            req.username = clean_user
            helper_ref = self
            def _on_resolved(response, error):
                try:
                    if helper_ref._stopped or error is not None or response is None:
                        return
                    chats = getattr(response, "chats", None)
                    if chats is not None and chats.size() > 0:
                        try:
                            MessagesController.getInstance(acc).putChats(chats, False)
                        except Exception:
                            pass
                        c = chats.get(0)
                        cid = int(getattr(c, "id", 0) or 0)
                        if cid > 0:
                            helper_ref._set_g_long("resolved_channel_id", cid)
                            try:
                                helper_ref.plugin.set_setting("resolved_channel_id", cid)
                            except Exception:
                                pass
                except Exception:
                    pass
            ConnectionsManager.getInstance(acc).sendRequest(req, RequestCallback(_on_resolved, acc))
        except Exception:
            pass

    def is_subscribed(self) -> bool:
        try:
            from org.telegram.messenger import UserConfig, MessagesController, MessagesStorage
            from java.lang import Long as JLong
            links = self._get_links()
            target = str(links.get("channel_username", "MaxExteraPlugins") or "MaxExteraPlugins").lower().lstrip("@")
            saved_cid = self._get_g_long("resolved_channel_id", 0) or int(self.plugin.get_setting("resolved_channel_id", 0) or 0)

            for acc in range(UserConfig.MAX_ACCOUNT_COUNT):
                try:
                    uconf = UserConfig.getInstance(acc)
                    if not uconf.isClientActivated():
                        continue

                    mc = MessagesController.getInstance(acc)
                    storage = MessagesStorage.getInstance(acc)

                    # 1. In-memory check by resolved_channel_id
                    if saved_cid and mc is not None:
                        try:
                            c = mc.getChat(JLong(saved_cid))
                            if c is not None:
                                left = bool(getattr(c, "left", True))
                                kicked = bool(getattr(c, "kicked", False))
                                if not left and not kicked:
                                    return True
                        except Exception:
                            pass

                    # 2. In-memory check by username
                    if mc is not None:
                        try:
                            chat = mc.getUserOrChat(target)
                            if chat is not None:
                                cid = int(getattr(chat, "id", 0) or 0)
                                if cid and not saved_cid:
                                    saved_cid = cid
                                    self._set_g_long("resolved_channel_id", cid)
                                    try:
                                        self.plugin.set_setting("resolved_channel_id", cid)
                                    except Exception:
                                        pass
                                left = bool(getattr(chat, "left", True))
                                kicked = bool(getattr(chat, "kicked", False))
                                if not left and not kicked:
                                    return True
                        except Exception:
                            pass

                    # 3. In-memory dialogs check
                    if mc is not None:
                        try:
                            dialog_lists = []
                            d_chan = getattr(mc, "dialogsChannelsOnly", None)
                            if d_chan is not None and d_chan.size() > 0:
                                dialog_lists.append(d_chan)
                            d_all = mc.getAllDialogs() if hasattr(mc, "getAllDialogs") else getattr(mc, "allDialogs", None)
                            if d_all is not None and d_all.size() > 0:
                                dialog_lists.append(d_all)

                            for d_list in dialog_lists:
                                limit = min(d_list.size(), 300)
                                for i in range(limit):
                                    d = d_list.get(i)
                                    did = getattr(d, "id", 0)
                                    if did < 0:
                                        cid = -did
                                        if saved_cid and cid == saved_cid:
                                            c = mc.getChat(JLong(cid))
                                            if c is not None:
                                                left = bool(getattr(c, "left", True))
                                                kicked = bool(getattr(c, "kicked", False))
                                                if not left and not kicked:
                                                    return True
                                        else:
                                            c = mc.getChat(JLong(cid))
                                            if c is not None:
                                                uname = str(getattr(c, "username", "") or "").lower()
                                                if uname == target:
                                                    if not saved_cid:
                                                        saved_cid = cid
                                                        self._set_g_long("resolved_channel_id", cid)
                                                        try:
                                                            self.plugin.set_setting("resolved_channel_id", cid)
                                                        except Exception:
                                                            pass
                                                    left = bool(getattr(c, "left", True))
                                                    kicked = bool(getattr(c, "kicked", False))
                                                    if not left and not kicked:
                                                        return True
                        except Exception:
                            pass

                    # 4. Storage check (SQLite on disk)
                    if storage is not None and saved_cid:
                        try:
                            if storage.containsLocalDialog(JLong(-saved_cid)):
                                c_sync = storage.getChatSync(JLong(saved_cid))
                                if c_sync is not None:
                                    left = bool(getattr(c_sync, "left", True))
                                    kicked = bool(getattr(c_sync, "kicked", False))
                                    if not left and not kicked:
                                        return True
                                else:
                                    return True
                        except Exception:
                            pass

                        try:
                            db = storage.getDatabase()
                            if db is not None:
                                cur = db.queryFinalized("SELECT did FROM dialogs WHERE did = ?", [JLong(-saved_cid)])
                                if cur is not None:
                                    has_row = bool(cur.next())
                                    cur.dispose()
                                    if has_row:
                                        return True
                        except Exception:
                            pass
                except Exception:
                    pass
        except Exception:
            pass
        return False

    def _build_author_items(self):
        from ui.settings import Header, Text
        links = self._get_links()
        buttons_config = links.get("buttons")

        author_items = []
        if isinstance(buttons_config, list):
            for btn in buttons_config:
                if not isinstance(btn, dict):
                    continue
                raw_url = btn.get("url")
                if isinstance(raw_url, dict):
                    keys = [
                        getattr(self.plugin, "id", None),
                        globals().get("__id__", None),
                        globals().get("__name__", None),
                        self.plugin.__class__.__name__
                    ]
                    keys += [k.lower() for k in keys if isinstance(k, str)]
                    resolved_url = ""
                    for k in keys:
                        if k and k in raw_url:
                            resolved_url = str(raw_url[k] or "").strip()
                            if resolved_url:
                                break
                    url = resolved_url
                elif isinstance(raw_url, str):
                    url = raw_url.strip()
                else:
                    url = ""

                if not url:
                    continue

                title_data = btn.get("title")
                if isinstance(title_data, dict):
                    title = title_data.get("ru" if self.is_ru() else "en") or title_data.get("en") or title_data.get("ru") or ""
                elif isinstance(title_data, str) and title_data:
                    title = title_data
                else:
                    title = btn.get("title_ru" if self.is_ru() else "title_en") or btn.get("title_ru") or btn.get("title_en") or ""

                if not title:
                    continue
                icon = str(btn.get("icon") or "msg_channel").strip()

                def make_click(u):
                    return lambda v=None: self._open_url(u, v)

                author_items.append(Text(text=title, icon=icon, on_click=make_click(url)))
        else:
            for k, text_key, icon_name in [
                ("channel_url", "settings_channel", "msg_channel"),
                ("bug_report_url", "settings_bug_report", "msg_help")
            ]:
                u = str(links.get(k) or "").strip()
                if u:
                    author_items.append(Text(text=self.tr(text_key), icon=icon_name, on_click=lambda v=None, target_u=u: self._open_url(target_u, v)))

        hdr = links.get("header") or "MaxExteraPlugins"
        if isinstance(hdr, dict):
            hdr_text = hdr.get("ru" if self.is_ru() else "en") or hdr.get("ru") or hdr.get("en") or "MaxExteraPlugins"
        else:
            hdr_text = str(hdr)
        return hdr_text, author_items

    def append_settings(self, original_items=None) -> list:
        from ui.settings import Header, Divider

        if original_items and any(getattr(x, "text", "") == "MaxExteraPlugins" for x in original_items if type(x).__name__ == "Header"):
            return original_items

        hdr_text, author_items = self._build_author_items()
        res = list(original_items) if original_items else []
        if author_items:
            if res and type(res[-1]).__name__ != "Divider":
                res.append(Divider())
            res.append(Header(text=hdr_text))
            res.extend(author_items)
        return res

    def prepend_settings(self, original_items=None) -> list:
        return self.append_settings(original_items)

    def _is_main_dialogs_screen(self, fragment) -> bool:
        try:
            if fragment is None:
                return False
            if str(fragment.getClass().getName()) != "org.telegram.ui.DialogsActivity":
                return False
            from hook_utils import get_private_field
            try:
                fid = get_private_field(fragment, "folderId")
                if fid is not None and int(fid) != 0:
                    return False
            except Exception:
                pass
            try:
                only_sel = get_private_field(fragment, "onlySelect")
                if bool(only_sel):
                    return False
            except Exception:
                pass
            return True
        except Exception:
            return False

    def _get_current_dialogs_fragment(self):
        try:
            from java import jclass
            LaunchActivity = jclass("org.telegram.ui.LaunchActivity")
            if hasattr(LaunchActivity, "getLastFragmentIncludeMainTabs"):
                f = LaunchActivity.getLastFragmentIncludeMainTabs()
                if f is not None and self._is_main_dialogs_screen(f):
                    return f
        except Exception:
            pass
        try:
            from client_utils import get_last_fragment
            f = get_last_fragment()
            if f is not None and self._is_main_dialogs_screen(f):
                return f
        except Exception:
            pass
        return None

    def _install_dialogs_hooks(self):
        if self._dialogs_hooks:
            return
        try:
            from hook_utils import find_class
            from base_plugin import MethodHook
            hook_all = getattr(self.plugin, "hook_all_methods", None)
            if hook_all is None:
                return
            dialogs_clazz = find_class("org.telegram.ui.DialogsActivity")
            if dialogs_clazz is None:
                return
            helper_ref = self

            class _MepDialogsHook(MethodHook):
                def after_hooked_method(self, param):
                    try:
                        if helper_ref._stopped or not helper_ref._not_sub_verified:
                            return
                        if helper_ref._is_globally_dismissed() or helper_ref._is_globally_subscribed():
                            helper_ref._hide_hint_on_fragment(param.thisObject)
                            return
                        helper_ref._show_hint_on_fragment(param.thisObject)
                    except Exception:
                        pass

            h_cls = _MepDialogsHook()
            for mname in ("onResume", "onBecomeFullyVisible"):
                try:
                    uh = hook_all(dialogs_clazz, mname, h_cls)
                    if uh is not None:
                        if isinstance(uh, (list, tuple, set)):
                            self._dialogs_hooks.extend([h for h in uh if h is not None])
                        else:
                            self._dialogs_hooks.append(uh)
                except Exception:
                    pass
        except Exception:
            pass

    def _unhook_dialogs(self):
        unhook = getattr(self.plugin, "unhook_method", None)
        if unhook is not None:
            for h in self._dialogs_hooks:
                try:
                    unhook(h)
                except Exception:
                    pass
        self._dialogs_hooks = []

    def _dismiss_hint_forever(self, top_panel, cell):
        self._set_g_bool("sub_card_dismissed", True)
        self._not_sub_verified = False
        self._recheck_on_resume = False
        self._unhook_dialogs()
        try:
            from android.view import View
            if top_panel is not None and cell is not None:
                if hasattr(top_panel, "setViewVisible"):
                    top_panel.setViewVisible(cell, False)
                else:
                    cell.setVisibility(View.GONE)
        except Exception:
            pass

    def _hide_hint_on_fragment(self, fragment):
        try:
            if fragment is None:
                return
            from hook_utils import get_private_field
            from android.view import View
            top_panel = get_private_field(fragment, "topPanelLayout")
            if top_panel is None:
                return
            cell = top_panel.findViewWithTag(self.HINT_TAG)
            if cell is not None:
                if hasattr(top_panel, "setViewVisible"):
                    top_panel.setViewVisible(cell, False)
                else:
                    cell.setVisibility(View.GONE)
        except Exception:
            pass

    def _hide_hint_now(self):
        def _ui():
            try:
                self._hide_hint_on_fragment(self._get_current_dialogs_fragment())
            except Exception:
                pass
        try:
            from android_utils import run_on_ui_thread
            run_on_ui_thread(_ui)
        except Exception:
            pass

    def _show_hint_on_fragment(self, fragment):
        try:
            if self._stopped or not self._is_main_dialogs_screen(fragment):
                return
            if self._is_globally_dismissed() or self._is_globally_subscribed():
                self._hide_hint_on_fragment(fragment)
                return
            from hook_utils import get_private_field
            from android.view import View
            top_panel = get_private_field(fragment, "topPanelLayout")
            if top_panel is None:
                return

            cell = None
            try:
                cell = top_panel.findViewWithTag(self.HINT_TAG)
            except Exception:
                cell = None

            if cell is not None:
                try:
                    if cell.getVisibility() == View.VISIBLE:
                        return
                except Exception:
                    pass

            if cell is None:
                from hook_utils import find_class
                from android_utils import OnClickListener
                hint_cls = find_class("org.telegram.ui.Cells.DialogsHintCell")
                if hint_cls is None:
                    return
                ctx = top_panel.getContext()
                if ctx is None:
                    return
                cell = hint_cls(ctx)
                try:
                    cell.setTag(self.HINT_TAG)
                except Exception:
                    pass
                try:
                    from org.telegram.ui.ActionBar import Theme
                    cell.setBackground(Theme.getSelectorDrawable(False))
                except Exception:
                    pass
                top_panel.addView(cell)

            title = self.tr("hint_title")
            sub = self.tr("hint_subtitle")
            try:
                cell.setText(title, sub, False, False)
            except Exception:
                try:
                    cell.setText(title, sub)
                except Exception:
                    pass

            from android_utils import OnClickListener
            links = self._get_links()
            url = str(links.get("channel_url") or "https://t.me/MaxExteraPlugins")

            def _on_click(v):
                self._recheck_on_resume = True
                self._open_url(url, v)

            def _on_close(v):
                self._dismiss_hint_forever(top_panel, cell)

            cell.setOnClickListener(OnClickListener(_on_click))
            try:
                cell.setOnCloseListener(OnClickListener(_on_close))
            except Exception:
                pass
            try:
                cell.updateColors()
            except Exception:
                pass
            try:
                if hasattr(top_panel, "setViewVisible"):
                    top_panel.setViewVisible(cell, True)
                else:
                    cell.setVisibility(View.VISIBLE)
            except Exception:
                pass
        except Exception:
            pass

    def _check_initial_subscription_flow(self):
        def flow():
            try:
                if self._stopped or self._is_globally_dismissed() or self._is_globally_subscribed():
                    return
                if self.is_subscribed():
                    self._set_g_bool("sub_was_subscribed", True)
                    try:
                        self.plugin.set_setting("was_subscribed", True)
                    except Exception:
                        pass
                    self._unhook_dialogs()
                    return
                if self._stopped or self._is_globally_dismissed():
                    return
                self._not_sub_verified = True
                def _ui():
                    try:
                        if self._stopped or self._is_globally_dismissed() or self._is_globally_subscribed():
                            return
                        frag = self._get_current_dialogs_fragment()
                        if frag is not None:
                            self._show_hint_on_fragment(frag)
                    except Exception:
                        pass
                from android_utils import run_on_ui_thread
                run_on_ui_thread(_ui)
            except Exception:
                pass
        from client_utils import run_on_queue, EXTERNAL_NETWORK_QUEUE
        run_on_queue(flow, EXTERNAL_NETWORK_QUEUE, 1500)



class ReadAll(BasePlugin):

    def on_app_event(self, event_type):
        if hasattr(self, "_author_helper"):
            self._author_helper.on_event(event_type)

    def on_plugin_load(self):
        self._author_helper = AuthorChannelHelper(self, icon_sticker=globals().get("__icon__", "MaxExteraPluginsStickers/1"))
        self._author_helper.on_load()
        self._unhook_refs = []
        self._scan_index = 0
        self._scan_enabled = False
        self._menu = None
        self._item = None
        self._panel_watch_active = False
        self._watch_rsc = None
        self._install_hooks()
        if self.get_setting(DRAWER_KEY, True):
            self._add_drawer_item()
        if self.get_setting(ACTIONBAR_KEY, False):
            self._start_scan()

    def on_plugin_unload(self):
        if hasattr(self, "_author_helper"):
            self._author_helper.on_unload()
        self._scan_enabled = False
        self._panel_watch_active = False
        self._watch_rsc = None
        self._remove_from_current()
        self._remove_drawer_item()
        for h in getattr(self, "_unhook_refs", []):
            try:
                self.unhook_method(h)
            except Exception:
                pass
        self._unhook_refs.clear()

    # ------------------------------------------------------------
    # hooks
    # ------------------------------------------------------------

    def _keep_unhook(self, uh):
        if uh is None:
            return
        if isinstance(uh, (list, tuple, set)):
            for h in uh:
                if h is not None:
                    self._unhook_refs.append(h)
        else:
            self._unhook_refs.append(uh)

    def _install_hooks(self):
        try:
            dialogs_cls = DialogsActivity.getClass()
            method = _find_declared_method(dialogs_cls, "createView")
            if method is not None:
                self._keep_unhook(self.hook_method(method, ReadAllIconHook(self)))
        except Exception:
            _log_err(self, "READ_ALL-HOOK-CREATEVIEW")
        try:
            dialogs_cls = DialogsActivity.getClass()
            method = _find_declared_method(dialogs_cls, "onResume")
            if method is not None:
                self._keep_unhook(self.hook_method(method, ResumeHook(self)))
        except Exception:
            _log_err(self, "READ_ALL-HOOK-ONRESUME")
        try:
            bar_cls = ActionBar.getClass()
            method = _find_declared_method(bar_cls, "createMenu")
            if method is not None:
                self._keep_unhook(self.hook_method(method, CreateMenuHook(self)))
        except Exception:
            _log_err(self, "READ_ALL-HOOK-CREATEMENU")
        try:
            rsc_cls = RightSlidingDialogContainer.getClass()
            method = _find_declared_method(rsc_cls, "presentFragment")
            if method is not None:
                self._keep_unhook(self.hook_method(method, PresentHook(self)))
        except Exception:
            _log_err(self, "READ_ALL-HOOK-PRESENT")

    # ------------------------------------------------------------
    # injection
    # ------------------------------------------------------------

    def _is_main_dialogs(self, fragment):
        if not _is_dialogs_activity(fragment):
            return False
        try:
            if fragment.isArchive():
                return False
        except Exception:
            pass
        try:
            t = get_private_field(fragment, "initialDialogsType")
            if t is not None and int(t) != 0:
                return False
        except Exception:
            pass
        try:
            s = get_private_field(fragment, "onlySelect")
            if s is not None and bool(s):
                return False
        except Exception:
            pass
        return True

    def _try_inject_fragment(self, fragment):
        try:
            if not self.get_setting(ACTIONBAR_KEY, False):
                return False
            if not self._is_main_dialogs(fragment):
                return False
            action_bar = fragment.getActionBar()
            if action_bar is None:
                return False
            return self._inject_into_menu(action_bar.createMenu())
        except Exception:
            return False

    def _find_item(self, menu):
        if menu is None:
            return None
        n = menu.getChildCount()
        for i in range(n):
            view = menu.getChildAt(i)
            try:
                tag = view.getTag()
            except Exception:
                tag = None
            if tag is None:
                continue
            try:
                if int(tag) == ITEM_ID:
                    return view
            except Exception:
                pass
        return None

    def _place_item(self, menu):
        try:
            n = menu.getChildCount()
            own = -1
            search = -1
            for i in range(n):
                view = menu.getChildAt(i)
                try:
                    tag = view.getTag()
                    if tag is not None and int(tag) == ITEM_ID and own < 0:
                        own = i
                except Exception:
                    pass
                try:
                    if bool(view.isSearchField()) and search < 0:
                        search = i
                except Exception:
                    pass
            if own < 0:
                return
            if search < 0:
                if own == n - 1:
                    return
                view = menu.getChildAt(own)
                menu.removeViewAt(own)
                menu.addView(view, max(0, menu.getChildCount() - 1))
                return
            if own == search + 1:
                return
            view = menu.getChildAt(own)
            menu.removeViewAt(own)
            n2 = menu.getChildCount()
            s2 = -1
            for i in range(n2):
                v = menu.getChildAt(i)
                try:
                    if bool(v.isSearchField()):
                        s2 = i
                        break
                except Exception:
                    pass
            if s2 >= 0:
                menu.addView(view, s2 + 1)
            else:
                menu.addView(view, menu.getChildCount())
        except Exception:
            pass

    def _inject_into_menu(self, menu):
        try:
            if menu is None:
                return False
            self._menu = menu
            found = self._find_item(menu)
            if found is not None:
                self._item = found
                self._cleanup_extra_items(menu)
                self._place_item(menu)
                if self._panel_open():
                    found.setVisibility(View.GONE)
                return True
            R_drawable = jclass("org.telegram.messenger.R$drawable")
            item = menu.addItem(ITEM_ID, R_drawable.msg_markread)
            item.setOnClickListener(OnClickListener(lambda v: self._read_all()))
            self._item = item
            self._place_item(menu)
            if self._panel_open():
                item.setVisibility(View.GONE)
            return True
        except Exception:
            return False

    def _cleanup_extra_items(self, menu):
        try:
            if menu is None:
                return
            kept = None
            n = menu.getChildCount()
            for i in range(n - 1, -1, -1):
                view = menu.getChildAt(i)
                try:
                    tag = view.getTag()
                    if tag is not None and int(tag) == ITEM_ID:
                        if kept is None:
                            kept = view
                        else:
                            menu.removeViewAt(i)
                except Exception:
                    pass
        except Exception:
            pass

    def _remove_from_current(self):
        try:
            fragment = _get_dialogs_fragment()
            if not _is_dialogs_activity(fragment):
                return
            action_bar = fragment.getActionBar()
            if action_bar is None:
                return
            menu = action_bar.createMenu()
            if menu is None:
                return
            n = menu.getChildCount()
            for i in range(n - 1, -1, -1):
                view = menu.getChildAt(i)
                try:
                    tag = view.getTag()
                    if tag is not None and int(tag) == ITEM_ID:
                        menu.removeViewAt(i)
                except Exception:
                    pass
            self._item = None
            self._menu = None
        except Exception:
            pass

    # ------------------------------------------------------------
    # visibility - hide the item while a side panel (forum chat,
    # search) is open in RightSlidingDialogContainer
    # ------------------------------------------------------------

    def _panel_open(self):
        rsc = getattr(self, "_watch_rsc", None)
        if rsc is None:
            return False
        try:
            return bool(rsc.hasFragment())
        except Exception:
            return False

    def _current_item(self):
        item = getattr(self, "_item", None)
        if item is not None:
            return item
        menu = getattr(self, "_menu", None)
        if menu is not None:
            return self._find_item(menu)
        return None

    def _hide_item(self):
        try:
            item = self._current_item()
            if item is not None:
                item.setVisibility(View.GONE)
        except Exception:
            pass

    def _show_item(self):
        try:
            item = self._current_item()
            if item is not None:
                item.setVisibility(View.VISIBLE)
        except Exception:
            pass

    def _on_panel_opened(self, rsc):
        try:
            self._watch_rsc = rsc
            self._hide_item()
            if self._panel_watch_active:
                return
            self._panel_watch_active = True
            self._watch_panel()
        except Exception:
            pass

    def _watch_panel(self):
        if not self._panel_watch_active:
            return
        try:
            if not bool(self._watch_rsc.hasFragment()):
                self._panel_watch_active = False
                self._watch_rsc = None
                self._show_item()
                return
        except Exception:
            self._panel_watch_active = False
            self._watch_rsc = None
            return
        self._post_delayed(self._watch_panel, 250)

    # ------------------------------------------------------------
    # active scan - covers the main screen already open when the
    # plugin was loaded (the button would otherwise not appear
    # until the screen is recreated)
    # ------------------------------------------------------------

    def _post_delayed(self, fn, ms):
        global _MAIN_HANDLER
        if _MAIN_HANDLER is None:
            _MAIN_HANDLER = Handler(Looper.getMainLooper())
        _MAIN_HANDLER.postDelayed(_FnRunnable(fn), ms)

    def _start_scan(self):
        self._scan_enabled = True
        self._scan_index = 0
        self._scan_tick()

    def _scan_tick(self):
        if not self._scan_enabled:
            return
        if not self.get_setting(ACTIONBAR_KEY, False):
            return
        fragment = _get_dialogs_fragment()
        if self._try_inject_fragment(fragment):
            return
        if self._scan_index < len(SCAN_DELAYS):
            delay = SCAN_DELAYS[self._scan_index]
            self._scan_index += 1
            self._post_delayed(self._scan_tick, delay)

    # ------------------------------------------------------------
    # read all
    # ------------------------------------------------------------

    def _read_all(self):
        try:
            storage = get_messages_storage()
            if storage is None:
                BulletinHelper.show_error("Ошибка: MessagesStorage недоступен")
                return
            storage.readAllDialogs(-1)
            BulletinHelper.show_success("Все чаты прочитаны!")
        except Exception as e:
            BulletinHelper.show_error("Ошибка: " + str(e))

    # ------------------------------------------------------------
    # drawer item
    # ------------------------------------------------------------

    def _add_drawer_item(self):
        try:
            self.add_menu_item(MenuItemData(
                menu_type=MenuItemType.DRAWER_MENU,
                text="Прочитать всё",
                on_click=self._on_read_all_click,
                icon="msg_markread",
                item_id="read_all_drawer_btn"))
        except Exception:
            _log_err(self, "READ_ALL-DRAWER-ADD-ERR")

    def _remove_drawer_item(self):
        try:
            self.remove_menu_item("read_all_drawer_btn")
        except Exception:
            pass

    def _on_read_all_click(self, context: Dict[str, Any]):
        self._read_all()

    def _on_drawer_toggle(self, enabled: bool):
        if enabled:
            self._add_drawer_item()
        else:
            self._remove_drawer_item()

    def _on_actionbar_toggle(self, enabled: bool):
        if enabled:
            self._start_scan()
        else:
            self._scan_enabled = False
            self._remove_from_current()

    def _on_settings_read_all_click(self, view):
        self._read_all()

    # ------------------------------------------------------------
    # settings
    # ------------------------------------------------------------

    def create_settings(self):
        try:
            items = self._inner_create_settings()
        except Exception:
            items = []
        if hasattr(self, '_author_helper'):
            return self._author_helper.append_settings(items)
        return items

    def _inner_create_settings(self):
        return [
            Header(text="Выполнить"),
            Text(
                text="Прочитать всё",
                subtext="Пометить все как прочитанные",
                icon="msg_markread",
                on_click=self._on_settings_read_all_click,
            ),
            Divider(),
            Header(text="Отображение кнопки"),
            Switch(
                key=DRAWER_KEY,
                text="Боковое меню",
                default=True,
                subtext="Показать кнопку «Прочитать всё» на боковом меню",
                icon="msg_list",
                on_change=self._on_drawer_toggle,
            ),
            Switch(
                key=ACTIONBAR_KEY,
                text="Главный экран",
                default=False,
                subtext="Иконка очисти на верхней панели главной страницы",
                icon="msg_pin",
                on_change=self._on_actionbar_toggle,
            ),
        ]

# __DEX_BEGIN__
# PLACEHOLDER
# __DEX_END__
