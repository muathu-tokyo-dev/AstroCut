"""Graphic layers in bottom-to-top paint order. A base entry uses the original clip style."""
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QComboBox, QCheckBox
from copy import deepcopy
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import (QWidget,QTreeWidget,QTreeWidgetItem,QInputDialog,QToolButton,QMenu,
    QHBoxLayout,QVBoxLayout,QDoubleSpinBox,QFormLayout,QPlainTextEdit,QFontComboBox,
    QPushButton,QColorDialog,QDialog,QDialogButtonBox,QLabel)
from ..model import new_id
from ..graphics import ancestors, inherited


def append_layer(c,kind,points=None):
    if not c.graphic_layers:
        c.graphic_layers.append(dict(base=True, kind=c.kind, id=new_id()))
    text = kind=="text"
    style = {"text":"New Text"} if text else {"shape":kind}
    if points:
        style.update(shape_points=points,shape_w=1.,shape_h=1.)
    c.graphic_layers.append(dict(kind="text" if text else "shape",style=style,id=new_id()))


class LayerTree(QTreeWidget):
    """Leaf row numbers refer to paint order, independent of expansion."""
    def __init__(self,stack):
        super().__init__(stack)
        self.stack=stack
        self.setHeaderHidden(True)
        self.setDragDropMode(self.DragDropMode.InternalMove)
        self.setSelectionMode(self.SelectionMode.ExtendedSelection)
        self.setToolTip("Drag onto a folder to move inside. Alt-drag in Program to move a single layer.")
        self.setExpandsOnDoubleClick(False)
        self.leaves={}
        self.groups={}

    def item(self,row):
        return self.leaves[row]

    def setCurrentRow(self,row):
        self.setCurrentItem(self.item(row))

    def currentRow(self):
        return getattr(self.currentItem(),"row_id",-1)

    def dropEvent(self,event):
        target=self.itemAt(event.position().toPoint())
        if self.stack.drop(self.currentItem(),target):
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
        else:
            event.ignore()


class LayerStack(QWidget):
    scopeChanged = pyqtSignal(bool)
    def __init__(self,s,c):
        super().__init__()
        self.s,self.c = s,c
        v = QVBoxLayout(self)
        v.setContentsMargins(0,4,0,4)
        row = QHBoxLayout()
        v.addLayout(row)
        row.addWidget(QLabel("Layers"))
        self.back = QToolButton()
        self.back.setText("Clips")
        self.back.clicked.connect(lambda: self.s.select([]))
        row.addWidget(self.back)
        row.addStretch()
        def action(text,tip,fn):
            b=QToolButton()
            b.setText(text)
            b.setToolTip(tip)
            b.clicked.connect(lambda:fn())
            row.addWidget(b)
            return b
        add=action("+","New Layer",lambda:None)
        menu=QMenu(add)
        for label,k in (("Text","text"),("Rectangle","rect"),("Ellipse","ellipse"),("Pen Path","path")):
            menu.addAction(label, lambda checked=False,kind=k:self.add(kind))
        add.setMenu(menu)
        add.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        action("↑","Bring Forward",lambda:self.move(1))
        action("↓","Send Backward",lambda:self.move(-1))
        action("Group","Group selected layers or ungroup",self.group)
        action("Edit","Layer Properties",self.edit)
        action("−","Delete Layer",self.remove)
        row = QHBoxLayout()
        v.addLayout(row)
        action("Duplicate", "Duplicate Layer", self.duplicate)
        action("Lock", "Lock or unlock selected layers", self.lock)
        row.addStretch()
        action("Rename","Rename selected layer or group",self.rename)
        self.list=LayerTree(self)
        self.list.setFixedHeight(154)
        self.list.itemDoubleClicked.connect(lambda node,_:self.rename() if node.gid else self.edit())
        self.list.itemChanged.connect(self.toggle)
        v.addWidget(self.list)
        self.list.currentItemChanged.connect(lambda *_:self.select(self.list.currentRow()))
        self.s.graphicSelected.connect(self.sync)
        self.refresh()

    def select(self, row):
        if row<0 and self.list.currentItem() and self.list.currentItem().gid:
            self.s.select_graphic(self.c.id,self.list.currentItem().gid)
        if 0 <= row < len(self.c.graphic_layers):
            self.s.select_graphic(self.c.id, self.c.graphic_layers[-1-row]["id"])

    def sync(self, cid, lid):
        if cid != self.c.id:
            return
        if lid in self.list.groups:
            node=self.list.groups[lid]
            if self.list.currentItem() is not node:
                self.list.blockSignals(True)
                self.list.setCurrentItem(node)
                self.list.blockSignals(False)
            return
        for row, layer in enumerate(reversed(self.c.graphic_layers)):
            if layer["id"] == lid and self.list.currentRow() != row:
                self.list.blockSignals(True)
                self.list.setCurrentRow(row)
                self.list.blockSignals(False)

    def lock(self):
        node=self.list.currentItem()
        if node and node.gid and not self.s.track_locked(self.c.track_id):
            if any(self.c.graphic_groups.get(g,{}).get("locked") for g in node.chain):
                return
            data=self.c.graphic_groups.setdefault(node.gid,{})
            data["locked"]=not data.get("locked")
            self.s.commit()
            self.refresh(group=node.gid)
            return
        ids = self.indices()
        if not ids or self.s.track_locked(self.c.track_id):
            return
        if any(self.c.graphic_groups.get(g,{}).get("locked") for i in ids for g in ancestors(self.c.graphic_layers[i])):
            return
        locked = not self.c.graphic_layers[ids[0]].get("locked")
        for i in ids:
            self.c.graphic_layers[i]["locked"] = locked
        self.s.commit()
        self.refresh(ids[0])

    def duplicate(self):
        ids = self.indices()
        if not ids or self.blocked(ids):
            return
        groups = {}
        for i in ids:
            item = deepcopy(self.c.graphic_layers[i])
            old, item["id"] = item["id"], new_id()
            if item.pop("base", False):
                from ..graphics import base_style
                item["style"] = base_style(self.c)
            if item.get("group"):
                item["group"] = groups.setdefault(item["group"], new_id())
                item["parents"] = [groups.setdefault(k, new_id()) if k else None
                                   for k in item.get("parents", [])]
            if not item.get("group"):
                item["x"] = item.get("x", 0.) + .025
            self.c.graphic_layers.append(item)
            for attr, keys in list(self.c.keyframes.items()):
                if attr.startswith(f"layer:{old}:"):
                    self.c.keyframes[attr.replace(old, item["id"], 1)] = deepcopy(keys)
        for old,new in groups.items():
            if old in self.c.graphic_groups:
                self.c.graphic_groups[new]=deepcopy(self.c.graphic_groups[old])
        self.s.commit()
        self.refresh()

    def blocked(self, ids):
        return self.s.track_locked(self.c.track_id) or any(inherited(self.c,self.c.graphic_layers[i],"locked") for i in ids)

    def rename(self,name=None):
        node=self.list.currentItem()
        if not node or self.blocked(node.ids):
            return
        if name is None:
            name,ok=QInputDialog.getText(self,"Rename","Name",text=node.text(0))
            if not ok:
                return
        if name.strip():
            data=self.c.graphic_groups.setdefault(node.gid,{}) if node.gid else self.c.graphic_layers[node.ids[0]]
            data["name"]=name.strip()
            self.s.commit()
            self.refresh(node.ids[0],node.gid)

    def drop(self,node,target):
        if not node or node is target or self.blocked(node.ids):
            return False
        dest=target.chain + ([target.gid] if target.gid else []) if target else []
        if (node.gid and node.gid in dest) or any(self.c.graphic_groups.get(g,{}).get("locked") for g in dest):
            return False
        layers=self.c.graphic_layers
        chosen=set(node.ids)
        rest=[x for i,x in enumerate(layers) if i not in chosen]
        moved=[x for i,x in enumerate(layers) if i in chosen]
        anchor=max(target.ids) if target else len(layers)
        at=sum(i not in chosen for i in range(anchor+1))
        for item in moved:
            path=ancestors(item)
            chain=dest+(path[path.index(node.gid):] if node.gid else [])
            item["group"]=chain[0] if chain else None
            item["parents"]=list(reversed(chain[1:]))
        layers[:]=rest[:at]+moved+rest[at:]
        self.s.commit()
        self.refresh(at,node.gid)
        return True

    def refresh(self,index=None,group=None):
        tree=self.list
        folded={g for g,n in tree.groups.items() if not n.isExpanded()}
        tree.blockSignals(True)
        tree.clear()
        tree.leaves.clear()
        tree.groups.clear()
        layers=self.c.graphic_layers
        def make(parent,name,data,gid,path):
            node=QTreeWidgetItem(parent, [("Locked  " if data.get("locked") else "")+name])
            node.gid,node.chain,node.ids=gid,path,[]
            node.setCheckState(0,Qt.CheckState.Unchecked if data.get("hidden") else Qt.CheckState.Checked)
            return node
        for row,item in enumerate(reversed(layers)):
            i=len(layers)-1-row
            path=ancestors(item)
            parent=tree
            for depth,gid in enumerate(path):
                if gid not in tree.groups:
                    data=self.c.graphic_groups.get(gid,{})
                    tree.groups[gid]=make(parent,data.get("name","Group"),data,gid,path[:depth])
                    tree.groups[gid].setExpanded(gid not in folded)
                parent=tree.groups[gid]
                parent.ids.append(i)
            style=item.get("style",{})
            name="Base · "+self.c.name if item.get("base") else style.get("text",style.get("shape","Layer")).split("\n")[0]
            node=make(parent,item.get("name",name),item,None,path)
            node.row_id=row
            node.ids.append(i)
            tree.leaves[row]=node
        tree.setVisible(bool(layers))
        self.back.setVisible(bool(layers))
        self.scopeChanged.emit(bool(layers))
        if layers:
            if group in tree.groups:
                tree.setCurrentItem(tree.groups[group])
            else:
                tree.setCurrentRow(0 if index is None else len(layers)-1-index)
        tree.blockSignals(False)
        if layers:
            self.select(tree.currentRow())

    def add(self,kind):
        if self.s.track_locked(self.c.track_id):
            return
        if kind=="path":
            self.s.pen_graphic=self.c.id
            self.s.pen_effect=None
            self.s.set_tool("pen")
            self.s.message.emit("Draw in Program and press Enter to close the path.",4000)
            return
        append_layer(self.c,kind)
        self.s.commit()
        self.refresh()
        if kind=="text":
            self.edit()

    def indices(self):
        return sorted({i for node in self.list.selectedItems() for i in node.ids})

    def toggle(self,node,*_):
        if not self.s.track_locked(self.c.track_id):
            data=self.c.graphic_groups.setdefault(node.gid,{}) if node.gid else self.c.graphic_layers[node.ids[0]]
            data["hidden"]=node.checkState(0)==Qt.CheckState.Unchecked
            self.s.commit()
        self.refresh(node.ids[0],node.gid)

    def group(self):
        ids=self.indices()
        if len(ids)<2 or self.blocked(ids):
            return
        layers=self.c.graphic_layers
        selected=self.list.selectedItems()
        gid=selected[0].gid if len(selected)==1 else None
        if gid:
            for i in ids:
                path=ancestors(layers[i])
                path.remove(gid)
                layers[i]["group"]=path[0] if path else None
                layers[i]["parents"]=list(reversed(path[1:]))
            self.c.graphic_groups.pop(gid,None)
            self.s.commit()
            self.refresh(ids[0])
            return
        group=new_id()
        # Never split an existing folder ID across two branches.
        selected_groups={node.gid for node in selected if node.gid}
        for i in ids:
            item=layers[i]
            path=ancestors(item)
            start=next((j for j,g in enumerate(path) if g in selected_groups),len(path))
            item["parents"]=list(reversed(path[start:]))
            item["group"]=group
        self.s.commit()
        self.refresh(ids[0],group)

    def move(self,d):
        ids=self.indices()
        layers=self.c.graphic_layers
        if not ids or self.blocked(ids) or ids[0]+d<0 or ids[-1]+d>=len(layers):
            return
        for i in (reversed(ids) if d>0 else ids):
            layers[i],layers[i+d]=layers[i+d],layers[i]
        self.s.commit()
        self.refresh(ids[0]+d,self.list.currentItem().gid)

    def remove(self):
        ids=self.indices()
        if not ids or self.blocked(ids):
            return
        for i in ids:
            item = self.c.graphic_layers[i]
            if not item.get("base"):
                prefix = f"layer:{item['id']}:"
                for key in [k for k in self.c.keyframes if k.startswith(prefix)]:
                    del self.c.keyframes[key]
        items=[x for i,x in enumerate(self.c.graphic_layers) if i not in ids or x.get("base")]
        self.c.graphic_layers=items
        self.s.commit()
        self.refresh()

    def edit(self):
        i=len(self.c.graphic_layers)-1-self.list.currentRow()
        if not 0<=i<len(self.c.graphic_layers) or self.blocked(self.indices()):
            return
        layer=self.c.graphic_layers[i]
        dlg=QDialog(self)
        dlg.setWindowTitle("Layer Properties")
        form=QFormLayout(dlg)
        controls={}
        transforms = {}
        playhead = self.s.playhead
        style=dict(layer.get("style",{}))
        def numeric(key,title,default,lo,hi,unit=1):
            b=QDoubleSpinBox()
            b.setRange(lo,hi)
            if key in ("x", "y", "scale", "opacity", "rotation"):
                attr = f"layer:{layer['id']}:{key}"
                b.setValue(self.c.value(attr, playhead)*unit)
                mark = QCheckBox("Keyframe")
                mark.setChecked(self.c.animated(attr))
                line = QHBoxLayout()
                line.addWidget(b)
                line.addWidget(mark)
                form.addRow(title, line)
                transforms[key] = (b, mark, unit, b.value())
                return
            b.setValue(style.get(key, default)*unit)
            controls[key]=lambda:b.value()/unit
            form.addRow(title,b)
        numeric("x","X offset (%)",0,-100,100,100)
        numeric("y","Y offset (%)",0,-100,100,100)
        numeric("scale","Scale (%)",1,1,1000,100)
        numeric("rotation","Rotation (°)",0,-3600,3600)
        numeric("opacity","Opacity (%)",1,0,100,100)
        pin = QComboBox()
        pin.addItems(["Center", "Left", "Right", "Top", "Bottom"])
        pin.setCurrentText(layer.get("pin", "Center"))
        form.addRow("Pin to Frame", pin)
        if layer.get("base"):
            form.addRow(QLabel("Use the style controls below the layer list to edit the base."))
        else:
            text=layer["kind"]=="text"
            if text:
                te=QPlainTextEdit(style["text"])
                form.addRow("Text",te)
                controls["text"]=te.toPlainText
                font=QFontComboBox()
                font.setCurrentFont(QFont(style.get("font_family","Arial")))
                form.addRow("Font",font)
                controls["font_family"]=lambda:font.currentFont().family()
                numeric("font_size","Size",72,6,600)
                numeric("paragraph_width","Paragraph Width (%)",0,0,100,100)
            else:
                numeric("shape_w","Width (%)",.4,1,200,100)
                numeric("shape_h","Height (%)",.15,1,200,100)
            key="color" if text else "fill"
            b=QPushButton(style.get(key,"#ffffff" if text else "#2d8ceb"))
            def pick():
                color=QColorDialog.getColor(QColor(b.text()),dlg)
                if color.isValid():
                    b.setText(color.name())
            b.clicked.connect(pick)
            form.addRow("Fill",b)
            controls[key]=b.text
        flags=QDialogButtonBox.StandardButton
        buttons=QDialogButtonBox(flags.Ok|flags.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        form.addRow(buttons)
        if dlg.exec():
            if pin.currentText() != layer.get("pin", "Center"):
                layer["pin"] = pin.currentText()
                layer["aspect"] = self.s.project.width / self.s.project.height
            for k, (box, mark, unit, initial) in transforms.items():
                attr = f"layer:{layer['id']}:{k}"
                if not mark.isChecked():
                    if self.c.animated(attr):
                        self.c.toggle_animation(attr, playhead)
                elif not self.c.animated(attr):
                    self.c.toggle_animation(attr, playhead)
                if box.value() != initial:
                    self.c.set_value(attr, playhead, box.value()/unit)
            if not layer.get("base"):
                style.update({k:fn() for k,fn in controls.items()})
                layer["style"]=style
            self.s.commit()
            self.refresh(i)
