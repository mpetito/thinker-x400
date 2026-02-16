import gi
import math

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk, GObject


class BedMap(Gtk.DrawingArea):
    __gsignals__ = {
        'point-clicked': (GObject.SignalFlags.RUN_FIRST, None, (int, int, float))  # (row, col, z_value)
    }
    
    def __init__(self, font_size, bm):
        super().__init__()
        self.set_hexpand(True)
        self.set_vexpand(True)
        
        # 启用事件
        self.add_events(Gdk.EventMask.TOUCH_MASK)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.connect("button-press-event", self.on_button_press)
        self.connect("draw", self.draw_graph)
        
        self.font_size = font_size
        self.font_spacing = round(self.font_size * 1.5)
        self.bm = list(reversed(bm)) if bm is not None else None
        
        # 存储点击事件相关数据
        self.rows = 0
        self.cols = 0
        self.cell_width = 0
        self.cell_height = 0
    
    def update_bm(self, bm):
        self.bm = list(reversed(bm)) if bm is not None else None
        if self.bm is not None:
            self.rows = len(self.bm)
            self.cols = len(self.bm[0]) if self.rows > 0 else 0
    
    def get_cell_at_position(self, x, y):
        """获取点击位置对应的网格单元格"""
        if self.bm is None or self.rows == 0 or self.cols == 0:
            return -1, -1
        
        # 获取绘图区域大小
        width = self.get_allocated_width()
        height = self.get_allocated_height()
        
        # 计算单元格大小
        self.cell_width = width / self.cols
        self.cell_height = height / self.rows
        
        # 计算点击位置对应的单元格
        col = int(x / self.cell_width)
        row = int(y / self.cell_height)
        
        # 确保索引在有效范围内
        if 0 <= row < self.rows and 0 <= col < self.cols:
            # 注意：由于我们反转了bm（为了显示正确），这里的row索引需要转换
            # 但为了保持与bm数据的一致性，我们返回原始索引
            # 实际上bm已经被反转了，所以点击的视觉行和bm数据行是相反的
            # 为了简化，我们返回视觉行（即用户看到的行）
            return row, col
        
        return -1, -1
    
    def on_button_press(self, widget, event):
        """处理鼠标点击事件"""
        if event.button == 1:  # 左键点击
            row, col = self.get_cell_at_position(event.x, event.y)
            if row != -1 and col != -1:
                # 重要：由于bm被反转了，我们需要反转行索引来获取正确的数据
                # 但是注意：self.bm已经是被反转过的（list(reversed(bm))）
                # 所以 row 已经是正确的视觉行，不需要再反转
                z_value = self.bm[row][col]
                
                # 发射信号，传递行、列和Z值
                # 传递视觉行（用户看到的行）
                self.emit('point-clicked', row, col, z_value)
                return True
        return False
    
    def draw_graph(self, da, ctx):
        width = da.get_allocated_width()
        height = da.get_allocated_height()
        # Styling
        ctx.set_line_width(1)
        ctx.set_font_size(self.font_size)

        if self.bm is None:
            ctx.move_to(self.font_spacing, height / 2)
            ctx.set_source_rgb(0.5, 0.5, 0.5)
            # ctx.show_text(_("No mesh has been loaded"))  无法正确显示中文
            ctx.stroke()
            return

        rows = len(self.bm)
        columns = len(self.bm[0])
        
        # 计算单元格大小
        self.cell_width = width / columns
        self.cell_height = height / rows
        
        for i, row in enumerate(self.bm):
            # 视觉行（从上到下）i对应的数据行是self.rows - i - 1
            visual_row = self.rows - i - 1
            
            ty = height / rows * i
            by = ty + height / rows
            for j, column in enumerate(row):
                lx = width / columns * j
                rx = lx + width / columns
                
                # Colors
                ctx.set_source_rgb(*self.colorbar(column))
                ctx.move_to(lx, ty)
                ctx.line_to(lx, by)
                ctx.line_to(rx, by)
                ctx.line_to(rx, ty)
                ctx.close_path()
                ctx.fill()
                ctx.stroke()
                
                if rows > 16 or columns > 8:
                    continue
                
                # Numbers
                ctx.set_source_rgb(0, 0, 0)
                text = f"{column:.2f}"
                # 计算文本宽度以居中显示
                extents = ctx.text_extents(text)
                text_width = extents[2]  # 文本宽度
                text_height = extents[3]  # 文本高度
                
                # 计算文本位置（居中）
                text_x = (lx + rx) / 2 - text_width / 2
                text_y = (ty + by) / 2 + text_height / 2
                
                ctx.move_to(text_x, text_y)
                ctx.show_text(text)
                ctx.stroke()

    @staticmethod
    def colorbar(value):
        rmax = 0.25
        color = min(1, max(0, 1 - 1 / rmax * abs(value)))
        if value > 0:
            return [1, color, color]
        if value < 0:
            return [color, color, 1]
        return [1, 1, 1]