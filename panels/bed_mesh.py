import logging
import gi
import os
import time
import shutil
import copy

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Pango, GLib
from ks_includes.KlippyGcodes import KlippyGcodes
from ks_includes.screen_panel import ScreenPanel
from ks_includes.widgets.bedmap import BedMap

# 添加配置文件路径常量
CONFIG_DIR = "/home/mks/printer_data/config"
PRINTER_CFG_PATH = os.path.join(CONFIG_DIR, "printer.cfg")

class Panel(ScreenPanel):

    def __init__(self, screen, title):
        super().__init__(screen, title)
        self.show_create = False
        self.active_mesh = None
        self.profiles = {}

        # 添加内存存储修改点的数据结构
        self.mesh_modifications = {}
        self.modified_mesh_data = {}

        # 添加一个标志来跟踪编辑状态
        self.editing_point = None

        self.buttons = {
            'add': self._gtk.Button("increase", " " + _("Add profile"), "color1", self.bts, Gtk.PositionType.LEFT, 1),
            'calib': self._gtk.Button("refresh", " " + _("Calibrate"), "color3", self.bts, Gtk.PositionType.LEFT, 1),
            'clear': self._gtk.Button("cancel", " " + _("Clear"), "color2", self.bts, Gtk.PositionType.LEFT, 1),
            'tune': self._gtk.Button("tune", " " + _("Grid"), "color4", self.bts, Gtk.PositionType.LEFT, 1),
        }
        
        self.buttons['add'].connect("clicked", self.show_create_profile)
        self.buttons['add'].set_hexpand(True)
        self.buttons['clear'].connect("clicked", self.send_clear_mesh)
        self.buttons['clear'].set_hexpand(True)
        self.buttons['calib'].connect("clicked", self.calibrate_mesh)
        self.buttons['calib'].set_hexpand(True)
        self.buttons['tune'].connect("clicked", self.send_tuning_command)
        self.buttons['tune'].set_hexpand(True)       

        topbar = Gtk.Box(spacing=5)
        topbar.set_hexpand(True)
        topbar.set_vexpand(False)
        topbar.add(self.buttons['add'])
        topbar.add(self.buttons['clear'])
        topbar.add(self.buttons['calib'])
        topbar.add(self.buttons['tune'])

        # 创建所有配置文件的网格
        self.labels['profiles'] = Gtk.Grid()
        self.labels['profiles'].set_valign(Gtk.Align.CENTER)

        scroll = self._gtk.ScrolledWindow()
        scroll.add(self.labels['profiles'])
        scroll.set_vexpand(True)

        self.load_meshes()

        grid = self._gtk.HomogeneousGrid()
        grid.set_row_homogeneous(False)
        grid.attach(topbar, 0, 0, 2, 1)
        self.labels['map'] = BedMap(self._gtk.font_size, self.active_mesh)
        self.labels['map'].connect('point-clicked', self.on_point_clicked)

        if self._screen.vertical_mode:
            grid.attach(self.labels['map'], 0, 2, 2, 1)
            grid.attach(scroll, 0, 3, 2, 1)
            self.labels['map'].set_size_request(self._gtk.content_width, self._gtk.content_height * .4)
        else:
            grid.attach(self.labels['map'], 0, 2, 1, 1)
            grid.attach(scroll, 1, 2, 1, 1)
            
        self.labels['main_grid'] = grid
        self.content.add(self.labels['main_grid'])

    def activate(self):
        self.load_meshes()
        if not self._printer.get_stat('bed_mesh', 'profile_name') and 'default' in self.profiles:
            self.send_load_mesh(None, 'default')

    def activate_mesh(self, profile):
        if self.active_mesh is not None:
            self.profiles[self.active_mesh]['name'].get_style_context().remove_class("button_active")
        if profile == "":
            self.active_mesh = None
            self.update_graph()
            self.buttons['clear'].set_sensitive(False)
            return
        if profile not in self.profiles:
            self.add_profile(profile)

        self.profiles[profile]['name'].get_style_context().add_class("button_active")
        self.active_mesh = profile
        self.update_graph(profile=profile)
        self.buttons['clear'].set_sensitive(True)

    def retrieve_bm(self, profile):
        """获取网格数据 - 优先返回内存中修改后的数据"""
        if profile is None:
            return None
        
        if profile in self.modified_mesh_data:
            return self.modified_mesh_data[profile]
        
        if profile == self.active_mesh:
            bm = self._printer.get_stat("bed_mesh")
            if bm is None:
                return None
            matrix = 'probed_matrix'
        else:
            bm = self._printer.get_config_section(f"bed_mesh {profile}")
            if bm is False:
                self.remove_profile(profile)
                return None
            matrix = 'points'
        
        return bm[matrix]

    def update_graph(self, widget=None, profile=None):
        """更新网格显示"""
        if profile is None:
            profile = self.active_mesh
        
        bm = self.retrieve_bm(profile)
        self.labels['map'].update_bm(bm)
        self.labels['map'].queue_draw()
        
        if profile in self.mesh_modifications and self.mesh_modifications[profile]:
            self._mark_profile_as_modified(profile)
        else:
            self._clear_profile_modification_mark(profile)

    def _mark_profile_as_modified(self, profile):
        """标记profile有未保存的修改"""
        if profile in self.profiles:
            self.profiles[profile]['name'].get_style_context().add_class("modified")
            if profile in self.mesh_modifications:
                count = len(self.mesh_modifications[profile])
                self.profiles[profile]['save'].set_tooltip_text(
                    _("Save {count} modification(s) to config file").format(count=count)
                )

    def _clear_profile_modification_mark(self, profile):
        """清除profile的修改标记"""
        if profile in self.profiles:
            self.profiles[profile]['name'].get_style_context().remove_class("modified")
            self.profiles[profile]['save'].set_tooltip_text(_("Save to config file"))

    def add_profile(self, profile):
        name = self._gtk.Button(label=f"<big><b>{profile}</b></big>")
        name.get_children()[0].set_use_markup(True)
        name.get_children()[0].set_line_wrap(True)
        name.get_children()[0].set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        name.set_vexpand(False)
        name.set_halign(Gtk.Align.START)
        name.connect("clicked", self.send_load_mesh, profile)
        name.connect("clicked", self.update_graph, profile)

        buttons = {
            "save": self._gtk.Button("complete", None, "color4", self.bts),
            "delete": self._gtk.Button("cancel", None, "color2", self.bts),
        }

        buttons["save"].connect("clicked", self._save_mesh_to_config, profile)
        buttons["delete"].connect("clicked", self.send_remove_mesh, profile)

        for b in buttons.values():
            b.set_hexpand(False)
            b.set_vexpand(False)
            b.set_halign(Gtk.Align.END)

        button_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        if profile != "default":
            button_box.add(buttons["save"])
        button_box.add(buttons["delete"])

        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        box.get_style_context().add_class("frame-item")
        box.pack_start(name, True, True, 0)
        box.pack_start(button_box, False, False, 0)

        self.profiles[profile] = {
            "name": name,
            "button_box": button_box,
            "row": box,
            "save": buttons["save"],
            "delete": buttons["delete"],
        }

        pl = list(self.profiles)
        if "default" in pl:
            pl.remove('default')
        profiles = sorted(pl)
        pos = profiles.index(profile) + 1 if profile != "default" else 0

        self.labels['profiles'].insert_row(pos)
        self.labels['profiles'].attach(self.profiles[profile]['row'], 0, pos, 1, 1)
        self.labels['profiles'].show_all()

    def back(self):
        if self.show_create is True:
            self.remove_create()
            return True
        elif hasattr(self, 'show_edit_z') and self.show_edit_z:
            self._return_to_main()
            return True
        return False

    def load_meshes(self):
        bm_profiles = self._printer.get_stat("bed_mesh", "profiles")
        for prof in bm_profiles:
            if prof not in self.profiles:
                self.add_profile(prof)

        for prof in list(self.profiles.keys()):
            if prof not in bm_profiles:
                self.remove_profile(prof)

    def process_busy(self, busy):
        for button in self.buttons:
            if button == 'clear':
                self.buttons[button].set_sensitive(self.active_mesh is not None)
                continue
            self.buttons[button].set_sensitive((not busy))
        for profile in self.profiles:
            self.profiles[profile]["save"].set_sensitive((not busy))
            self.profiles[profile]["delete"].set_sensitive((not busy))

    def process_update(self, action, data):
        if action == "notify_busy":
            self.process_busy(data)
            return
        if action != "notify_status_update":
            return
        
        if 'bed_mesh' in data and 'profile_name' in data['bed_mesh']:
            self.activate_mesh(data['bed_mesh']['profile_name'])
        
        if 'bed_mesh' in data:
            new_profiles = self._printer.get_stat("bed_mesh", "profiles")
            if hasattr(self, 'last_known_profiles'):
                if set(new_profiles) != set(self.last_known_profiles):
                    self.load_meshes()
            else:
                self.load_meshes()
            self.last_known_profiles = new_profiles

    def remove_create(self):
        if self.show_create is False:
            return

        self._screen.remove_keyboard()
        for child in self.content.get_children():
            self.content.remove(child)

        self.show_create = False
        self.content.add(self.labels['main_grid'])
        self.content.show()

    def remove_profile(self, profile):
        if profile not in self.profiles:
            return

        pl = list(self.profiles)
        if "default" in pl:
            pl.remove('default')
        profiles = sorted(pl)
        pos = profiles.index(profile) + 1 if profile != "default" else 0
        self.labels['profiles'].remove_row(pos)

        is_removing_active_profile = (self.active_mesh == profile)
        
        del self.profiles[profile]
        
        if is_removing_active_profile:
            if 'default' in self.profiles:
                self.active_mesh = 'default'
                self.activate_mesh('default')
            elif len(self.profiles) > 0:
                new_active = next(iter(self.profiles.keys()))
                self.active_mesh = new_active
                self.activate_mesh(new_active)
            else:
                self.active_mesh = None
                self.update_graph()
                self.buttons['clear'].set_sensitive(False)

    def show_create_profile(self, widget):
        for child in self.content.get_children():
            self.content.remove(child)

        if "create_profile" not in self.labels:
            pl = self._gtk.Label(_("Profile Name:"))
            pl.set_hexpand(False)
            self.labels['profile_name'] = Gtk.Entry()
            self.labels['profile_name'].set_text('')
            self.labels['profile_name'].set_hexpand(True)
            self.labels['profile_name'].connect("activate", self.create_profile)
            self.labels['profile_name'].connect("focus-in-event", self._screen.show_keyboard)

            save = self._gtk.Button("complete", _("Save"), "color3")
            save.set_hexpand(False)
            save.connect("clicked", self.create_profile)

            box = Gtk.Box()
            box.pack_start(self.labels['profile_name'], True, True, 5)
            box.pack_start(save, False, False, 5)

            self.labels['create_profile'] = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
            self.labels['create_profile'].set_valign(Gtk.Align.CENTER)
            self.labels['create_profile'].set_hexpand(True)
            self.labels['create_profile'].set_vexpand(True)
            self.labels['create_profile'].pack_start(pl, True, True, 5)
            self.labels['create_profile'].pack_start(box, True, True, 5)

        self.labels['profile_name'].set_text('')
        self.content.add(self.labels['create_profile'])
        self.labels['profile_name'].grab_focus_without_selecting()
        self.show_create = True

    def create_profile(self, widget):
        name = self.labels['profile_name'].get_text()
        if self.active_mesh is None:
            self.calibrate_mesh(None)

        self._screen._ws.klippy.gcode_script(f"BED_MESH_PROFILE SAVE={name}")
        self.remove_create()

    def calibrate_mesh(self, widget):
        self._screen.show_popup_message(_("Calibrating"), level=1)
        if self._printer.get_stat("toolhead", "homed_axes") != "xyz":
            self._screen._ws.klippy.gcode_script(KlippyGcodes.HOME)

        self._screen._ws.klippy.gcode_script("BED_MESH_CALIBRATE")

        if not self._printer.get_probe():
            self.menu_item_clicked(widget, {"name": _("Mesh calibrate"), "panel": "zcalibrate"})

    def send_clear_mesh(self, widget):
        self._screen._ws.klippy.gcode_script("BED_MESH_CLEAR")

    def send_load_mesh(self, widget, profile):
        """加载网格配置"""
        if (self.active_mesh and 
            self.active_mesh in self.mesh_modifications and 
            self.mesh_modifications[self.active_mesh]):
            
            buttons = [
                {"name": _("Load Anyway"), "response": Gtk.ResponseType.OK},
                {"name": _("Cancel"), "response": Gtk.ResponseType.CANCEL}
            ]
            
            text = _(
                "You have unsaved modifications for profile '{profile}'\n\n"
                "Loading a different profile will discard these changes\n\n"
                "Continue?"
            ).format(profile=self.active_mesh)
            
            label = Gtk.Label()
            label.set_markup(text)
            label.set_hexpand(True)
            label.set_halign(Gtk.Align.CENTER)
            label.set_vexpand(True)
            label.set_valign(Gtk.Align.CENTER)
            label.set_line_wrap(True)
            label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
            
            dialog = self._gtk.Dialog(
                self._screen,
                buttons,
                label,
                self._confirm_load_callback,
                profile
            )
            dialog.set_title(_("Unsaved Changes"))
        else:
            self._load_mesh_profile(profile)

    def _confirm_load_callback(self, dialog, response_id, new_profile):
        """确认加载回调"""
        self._gtk.remove_dialog(dialog)
        
        if response_id == Gtk.ResponseType.OK:
            if self.active_mesh in self.mesh_modifications:
                del self.mesh_modifications[self.active_mesh]
            if self.active_mesh in self.modified_mesh_data:
                del self.modified_mesh_data[self.active_mesh]
            
            self._load_mesh_profile(new_profile)
        else:
            self.update_graph(profile=self.active_mesh)

    def _load_mesh_profile(self, profile):
        """实际加载网格配置"""
        self._screen._ws.klippy.gcode_script(KlippyGcodes.bed_mesh_load(profile))
        self.update_graph(profile=profile)

    def _save_mesh_to_config(self, widget, profile):
        """保存网格到配置文件（点击保存按钮时调用）"""
        if profile not in self.mesh_modifications or not self.mesh_modifications[profile]:
            self._screen.show_popup_message(
                _("No changes to save for profile '{profile}'").format(profile=profile),
                level=1,
                timeout=2
            )
            return
        
        buttons = [
            {"name": _("Save and Restart"), "response": Gtk.ResponseType.OK},
            {"name": _("Cancel"), "response": Gtk.ResponseType.CANCEL}
        ]
        
        text = _(
            "Save {count} modification(s) for profile '{profile}'?\n\n"
            "This will:\n"
            "1. Save changes to printer.cfg\n"
            "2. Restart Klipper\n\n"
            "Continue?"
        ).format(
            count=len(self.mesh_modifications[profile]),
            profile=profile
        )
        
        label = Gtk.Label()
        label.set_markup(text)
        label.set_hexpand(True)
        label.set_halign(Gtk.Align.CENTER)
        label.set_vexpand(True)
        label.set_valign(Gtk.Align.CENTER)
        label.set_line_wrap(True)
        label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        
        dialog = self._gtk.Dialog(
            self._screen,
            buttons,
            label,
            self._save_to_config_callback,
            profile
        )
        dialog.set_title(_("Save Mesh to Config"))

    def _save_to_config_callback(self, dialog, response_id, profile):
        """保存到配置文件的回调"""
        self._gtk.remove_dialog(dialog)
        
        if response_id == Gtk.ResponseType.OK:
            self._write_modifications_to_config(profile)
            self._screen.show_popup_message(
                _("Saving configuration and restarting Klipper..."), 
                level=1,
                timeout=3
            )
        else:
            self._screen.show_popup_message(
                _("Save cancelled"),
                level=1,
                timeout=2
            )

    def _write_modifications_to_config(self, profile):
        """将内存中的修改写入配置文件"""
        self._screen._ws.klippy.gcode_script(KlippyGcodes.bed_mesh_save(profile))
        
        GLib.timeout_add(500, self._save_config_and_modify, profile)

    def _save_config_and_modify(self, profile):
        """保存配置到文件，然后修改文件"""
        self._screen._ws.klippy.gcode_script("SAVE_CONFIG")
        
        GLib.timeout_add(2000, self._modify_config_file_with_changes, profile)

    def _modify_config_file_with_changes(self, profile):
        """用内存中的修改更新配置文件"""
        if not os.path.exists(PRINTER_CFG_PATH):
            self._screen.show_popup_message(
                _("Error: printer.cfg not found"),
                level=2,
                timeout=3
            )
            return
        
        try:
            with open(PRINTER_CFG_PATH, 'r', encoding='utf-8') as f:
                content = f.read()
            
            modified_content = self._apply_modifications_to_content(content, profile)
            
            if modified_content == content:
                self._finalize_save(profile)
                return
            
            self._save_config_with_backup(modified_content, profile)
            
        except Exception as e:
            logging.error(f"Error modifying config file: {e}")
            self._screen.show_popup_message(
                _("Failed to save configuration"),
                level=2,
                timeout=3
            )

    def _apply_modifications_to_content(self, content, profile):
        """将内存中的修改应用到配置文件内容"""
        if profile not in self.mesh_modifications:
            return content
        
        lines = content.split('\n')
        modified = False
        in_target_section = False
        in_points_section = False
        current_point_row = -1
        
        current_mesh = self._printer.get_stat("bed_mesh")
        if not current_mesh or 'probed_matrix' not in current_mesh:
            return content
        
        matrix = current_mesh['probed_matrix']
        num_rows = len(matrix)
        
        modifications = self.mesh_modifications[profile]
        
        modifications_by_row = {}
        for (row, col), new_z in modifications.items():
            if row not in modifications_by_row:
                modifications_by_row[row] = {}
            modifications_by_row[row][col] = new_z
        
        target_section = f"#*# [bed_mesh {profile}]"
        
        for i, line in enumerate(lines):
            stripped = line.strip()
            
            if stripped == target_section:
                in_target_section = True
                continue
            
            if in_target_section:
                if stripped.startswith("#*# [") and not stripped.startswith(f"#*# [bed_mesh {profile}"):
                    break
                
                if stripped == "#*# points =":
                    in_points_section = True
                    current_point_row = -1
                    continue
                
                if in_points_section:
                    if line.startswith("#*#") and (',' in line) and not line.startswith("#*# ["):
                        current_point_row += 1
                        
                        config_row = num_rows - current_point_row - 1
                        
                        if config_row in modifications_by_row:
                            content_part = line[3:].strip()
                            if content_part.startswith('\t'):
                                content_part = content_part[1:].strip()
                            
                            numbers = [n.strip() for n in content_part.split(',')]
                            
                            for col, new_z in modifications_by_row[config_row].items():
                                if col < len(numbers):
                                    numbers[col] = f"{new_z:.6f}"
                                    modified = True
                            
                            if line[3:].startswith('\t'):
                                new_line = f"#*#\t{', '.join(numbers)}"
                            else:
                                new_line = f"#*#  {', '.join(numbers)}"
                            
                            lines[i] = new_line
        
        if modified:
            return '\n'.join(lines)
        else:
            return content

    def _save_config_with_backup(self, modified_content, profile):
        """保存配置文件"""
        try:
            # 直接写入修改后的内容
            with open(PRINTER_CFG_PATH, 'w', encoding='utf-8') as f:
                f.write(modified_content)
            
            # 同步文件系统
            os.system("sync")
            
            # 完成保存流程
            self._finalize_save(profile)
            
        except Exception as e:
            logging.error(f"Error saving config: {e}")
            self._screen.show_popup_message(
                _("Failed to save configuration."),
                level=2,
                timeout=3
            )

    def _finalize_save(self, profile):
        """完成保存流程"""
        if profile in self.mesh_modifications:
            del self.mesh_modifications[profile]
        
        if profile in self.modified_mesh_data:
            del self.modified_mesh_data[profile]
            

    def send_remove_mesh(self, widget, profile):
        buttons = [
            {"name": _("OK"), "response": Gtk.ResponseType.OK},
            {"name": _("Cancel"), "response": Gtk.ResponseType.CANCEL}
        ]

        text = _(
            "Are you sure you want to delete profile '{profile}'?\n\n"
            "It will be permanently deleted to the file after Klipper restarts\n\n"
            "Restart now?"
        ).format(profile=profile)

        label = Gtk.Label()
        label.set_markup(text)
        label.set_hexpand(True)
        label.set_halign(Gtk.Align.CENTER)
        label.set_vexpand(True)
        label.set_valign(Gtk.Align.CENTER)
        label.set_line_wrap(True)
        label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        
        self.remove_dialog = self._gtk.Dialog(
            self._screen,
            buttons,
            label,
            self._simple_remove_callback,
            profile
        )
        self.remove_dialog.set_title(_("Delete Profile"))

    def _simple_remove_callback(self, dialog, response_id, profile):
        self._gtk.remove_dialog(dialog)
        
        if response_id == Gtk.ResponseType.OK:
            self._screen._ws.klippy.gcode_script(KlippyGcodes.bed_mesh_remove(profile))
            self.remove_profile(profile)
            self._screen._ws.klippy.gcode_script("SAVE_CONFIG")
            self._screen.show_popup_message(
                _("Configuration deleted to file. Restarting Klipper service...").format(profile=profile),
                level=1,
                timeout=3
            )
        else:
            self._screen.show_popup_message(
                _("Deletion of profile '{profile}' was cancelled").format(profile=profile),
                level=2,
                timeout=2
            )
        
    def send_tuning_command(self, widget):
        self._screen.show_panel("tuning_settings_panel", _("Tuning Settings"))

    def on_point_clicked(self, widget, row, col, z_value):
        if self.active_mesh is None:
            self._screen.show_popup_message(
                _("Please load a mesh profile first"),
                level=2,
                timeout=2
            )
            return
        
        self._show_edit_dialog(row, col, z_value)

    def _show_edit_dialog(self, row, col, current_z):
        visual_row = row + 1
        visual_col = col + 1
        
        for child in self.content.get_children():
            self.content.remove(child)
        
        text = _(
            "Edit mesh point at position:\n"
            "Row: {row}, Column: {col}\n"
            "Current Z value: {current_z:.3f} mm\n\n"
            "Enter new Z value:"
        ).format(row=visual_row, col=visual_col, current_z=current_z)
        
        label = Gtk.Label()
        label.set_markup(text)
        label.set_hexpand(True)
        label.set_halign(Gtk.Align.CENTER)
        label.set_vexpand(True)
        label.set_valign(Gtk.Align.CENTER)
        label.set_line_wrap(True)
        label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        
        self.labels['z_edit_entry'] = Gtk.Entry()
        self.labels['z_edit_entry'].set_text(f"{current_z:.3f}")
        self.labels['z_edit_entry'].set_hexpand(True)
        self.labels['z_edit_entry'].connect("focus-in-event", self._screen.show_keyboard)

        save_button = self._gtk.Button("complete", _("Save"), "color3")
        save_button.set_hexpand(False)
        save_button.connect("clicked", self._save_z_edit, (row, col, current_z))
        
        input_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        input_row.pack_start(self.labels['z_edit_entry'], True, True, 0)
        input_row.pack_start(save_button, False, False, 0)
        
        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        main_box.set_valign(Gtk.Align.CENTER)
        main_box.set_hexpand(True)
        main_box.set_vexpand(True)
        main_box.pack_start(label, True, True, 0)
        main_box.pack_start(input_row, False, False, 0)

        self.content.add(main_box)
        self.content.show_all()
        
        self.editing_point = (row, col, current_z)
        self.show_edit_z = True
        
        self.labels['z_edit_entry'].grab_focus_without_selecting()

    def _save_z_edit(self, widget, data=None):
        try:
            if data is None and hasattr(self, 'editing_point'):
                row, col, old_z = self.editing_point
            elif data:
                row, col, old_z = data
            
            new_z_str = self.labels['z_edit_entry'].get_text()
            new_z = float(new_z_str)
            
            self._save_modification_to_memory(row, col, new_z)
            
        except ValueError:
            self._screen.show_popup_message(
                _("Invalid Z value. Please enter a number"),
                level=2,
                timeout=2
            )

    def _save_modification_to_memory(self, row, col, new_z):
        """将修改保存到内存中"""
        if self.active_mesh is None:
            self._screen.show_popup_message(
                _("No active mesh selected"),
                level=2,
                timeout=2
            )
            self._return_to_main()
            return
        
        profile = self.active_mesh
        
        if profile not in self.mesh_modifications:
            self.mesh_modifications[profile] = {}
        
        self.mesh_modifications[profile][(row, col)] = new_z
        
        self._update_memory_mesh_data(profile, row, col, new_z)
        
        self.update_graph(profile=profile)
        
        self._screen.show_popup_message(
            _("Point modified. Click 'Save' button to make changes permanent"),
            level=1,
            timeout=2
        )
        
        self._return_to_main()

    def _update_memory_mesh_data(self, profile, row, col, new_z):
        """更新内存中的网格数据"""
        if profile not in self.modified_mesh_data:
            original_bm = self.retrieve_bm(profile)
            if original_bm is None:
                return
            
            self.modified_mesh_data[profile] = copy.deepcopy(original_bm)
        
        matrix = self.modified_mesh_data[profile]
        num_rows = len(matrix)
        
        if num_rows > 0:
            data_row = num_rows - row - 1
            
            if 0 <= data_row < num_rows and col < len(matrix[data_row]):
                matrix[data_row][col] = new_z

    def _return_to_main(self):
        if hasattr(self._screen, 'remove_keyboard'):
            self._screen.remove_keyboard()
        
        for child in self.content.get_children():
            self.content.remove(child)
        
        self.content.add(self.labels['main_grid'])
        
        if 'z_edit_entry' in self.labels:
            del self.labels['z_edit_entry']
        
        self.show_edit_z = False
        self.editing_point = None
        
        self.content.show_all()