// SPDX-License-Identifier: GPL-2.0-or-later
//
// Tablet layout for the GNOME Shell 50 on-screen keyboard.
//
// Width: Keyboard._setActiveLevel() (js/ui/keyboard.js:1688) hands the key
// grid's column:row ratio to an AspectContainer, whose vfunc_allocate()
// (keyboard.js:64) narrows the box to that ratio and centres it. The height
// is fixed by Keyboard._relayout() (keyboard.js:1624) to a third of a
// landscape monitor, so on a 3392x2400 panel the keys take only the middle of
// the screen. The grid itself is homogeneous and expands (KeyContainer,
// keyboard.js:81), so giving the container a ratio no box can reach leaves
// its allocation untouched and the keys widen to the full keyboard.
//
// Editing row: the stock layouts have no Ctrl, Tab or arrow keys, and the
// shell keeps no clipboard history. A row above the keys sends Esc, Tab, the
// arrows and Ctrl+A/X/C/V through the keyboard's own virtual device
// (KeyboardController.keyvalPress/keyvalRelease, keyboard.js:2107). Recent
// clipboard text is collected from Meta.Selection owner changes, kept in
// memory only, at most HISTORY_SIZE entries, and dropped when the extension
// is disabled; the extension is not enabled on the lock screen, so the list
// is never shown there.
import Clutter from 'gi://Clutter';
import Meta from 'gi://Meta';
import St from 'gi://St';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import {Keyboard} from 'resource:///org/gnome/shell/ui/keyboard.js';

// Larger than any real width:height, so AspectContainer never narrows the box.
const FILL_RATIO = 1e6;
const HISTORY_SIZE = 10;
const LABEL_CHARS = 40;

const KEYS = [
    {label: 'Esc', keyval: Clutter.KEY_Escape},
    {label: 'Tab', keyval: Clutter.KEY_Tab},
    {label: '←', keyval: Clutter.KEY_Left},
    {label: '↑', keyval: Clutter.KEY_Up},
    {label: '↓', keyval: Clutter.KEY_Down},
    {label: '→', keyval: Clutter.KEY_Right},
    {label: 'Select all', ctrl: Clutter.KEY_a},
    {label: 'Cut', ctrl: Clutter.KEY_x},
    {label: 'Copy', ctrl: Clutter.KEY_c},
    {label: 'Paste', ctrl: Clutter.KEY_v},
    {label: 'Clipboard', history: true},
];

// Same outside-touch handling as the shell's LanguageSelectionPopup
// (keyboard.js:158): the keyboard is not a modal, so the menu closes itself.
class HistoryPopup extends PopupMenu.PopupMenu {
    constructor(sourceActor) {
        super(sourceActor, 0.5, St.Side.BOTTOM);
        sourceActor.connectObject('notify::mapped', () => {
            if (!sourceActor.is_mapped())
                this.close(true);
        }, this);
    }

    _onCapturedEvent(actor, event) {
        const target = global.stage.get_event_actor(event);
        if (target && (target === this.actor || this.actor.contains(target)))
            return Clutter.EVENT_PROPAGATE;
        const type = event.type();
        if (type === Clutter.EventType.BUTTON_RELEASE || type === Clutter.EventType.TOUCH_END)
            this.close(true);
        return Clutter.EVENT_STOP;
    }

    open(animate) {
        super.open(animate);
        global.stage.connectObject('captured-event', this._onCapturedEvent.bind(this), this);
    }

    close(animate) {
        super.close(animate);
        global.stage.disconnectObject(this);
    }

    destroy() {
        global.stage.disconnectObject(this);
        this.sourceActor.disconnectObject(this);
        super.destroy();
    }
}

export default class OskTabletExtension extends Extension {
    enable() {
        this._history = [];
        this._popup = null;
        this._original = {
            setActiveLevel: Keyboard.prototype._setActiveLevel,
            relayout: Keyboard.prototype._relayout,
        };
        const self = this;
        Keyboard.prototype._setActiveLevel = function (...args) {
            self._original.setActiveLevel.apply(this, args);
            self._fill(this);
        };
        Keyboard.prototype._relayout = function (...args) {
            self._original.relayout.apply(this, args);
            self._attach(this);
        };

        global.display.get_selection().connectObject('owner-changed',
            (selection, type) => {
                if (type === Meta.SelectionType.SELECTION_CLIPBOARD)
                    this._recordClipboard();
            }, this);

        const keyboard = Main.keyboard._keyboard;
        if (keyboard) {
            this._attach(keyboard);
            this._fill(keyboard);
        }
    }

    disable() {
        Keyboard.prototype._setActiveLevel = this._original.setActiveLevel;
        Keyboard.prototype._relayout = this._original.relayout;
        this._original = null;
        global.display.get_selection().disconnectObject(this);
        this._popup?.destroy();
        this._popup = null;
        this._history = null;

        const keyboard = Main.keyboard._keyboard;
        if (keyboard) {
            keyboard._erhaiEditBar?.destroy();
            delete keyboard._erhaiEditBar;
            if (keyboard._currentPage)
                keyboard._aspectContainer.setRatio(...keyboard._currentPage.getRatio());
        }
    }

    _fill(keyboard) {
        const container = keyboard._aspectContainer;
        if (!container)
            return;
        container._ratio = FILL_RATIO;
        container.queue_relayout();
    }

    _attach(keyboard) {
        if (keyboard._erhaiEditBar || !keyboard._aspectContainer)
            return;
        const bar = new St.BoxLayout({style_class: 'erhai-osk-edit-bar', x_expand: true});
        for (const spec of KEYS) {
            const button = new St.Button({
                label: spec.label,
                style_class: 'keyboard-key erhai-osk-edit-key',
                can_focus: false,
                x_expand: true,
            });
            const activate = () => this._activate(keyboard, spec, button);
            // Press handling as in the shell's Suggestions (keyboard.js:134):
            // act on press and stop the event so no focus moves.
            button.connect('button-press-event', () => {
                activate();
                return Clutter.EVENT_STOP;
            });
            button.connect('touch-event', (actor, event) => {
                if (event.type() !== Clutter.EventType.TOUCH_BEGIN)
                    return Clutter.EVENT_PROPAGATE;
                activate();
                return Clutter.EVENT_STOP;
            });
            bar.add_child(button);
        }
        keyboard.insert_child_below(bar, keyboard._aspectContainer);
        keyboard._erhaiEditBar = bar;
    }

    _activate(keyboard, spec, button) {
        const controller = keyboard._keyboardController;
        if (!controller)
            return;
        if (spec.history) {
            this._showHistory(keyboard, button);
        } else if (spec.ctrl) {
            this._sendCtrl(controller, spec.ctrl);
        } else {
            controller.keyvalPress(spec.keyval);
            controller.keyvalRelease(spec.keyval);
        }
    }

    _sendCtrl(controller, keyval) {
        controller.keyvalPress(Clutter.KEY_Control_L);
        controller.keyvalPress(keyval);
        controller.keyvalRelease(keyval);
        controller.keyvalRelease(Clutter.KEY_Control_L);
    }

    _recordClipboard() {
        St.Clipboard.get_default().get_text(St.ClipboardType.CLIPBOARD, (clipboard, text) => {
            if (!this._history || !text)
                return;
            this._history = [text, ...this._history.filter(t => t !== text)].slice(0, HISTORY_SIZE);
        });
    }

    _showHistory(keyboard, button) {
        this._popup?.destroy();
        this._popup = new HistoryPopup(button);
        if (this._history.length === 0) {
            const item = this._popup.addAction('No copied text yet', () => {});
            item.can_focus = false;
            item.setSensitive(false);
        }
        for (const text of this._history) {
            const oneLine = text.replace(/\s+/g, ' ').trim();
            const label = oneLine.length > LABEL_CHARS
                ? `${oneLine.slice(0, LABEL_CHARS)}…` : oneLine;
            const item = this._popup.addAction(label || '(blank)', () => {
                // set_text() makes the shell the clipboard owner before it
                // returns, so the paste request that follows reads this text.
                St.Clipboard.get_default().set_text(St.ClipboardType.CLIPBOARD, text);
                const controller = keyboard._keyboardController;
                if (controller)
                    this._sendCtrl(controller, Clutter.KEY_v);
            });
            item.can_focus = false;
        }
        Main.layoutManager.addTopChrome(this._popup.actor);
        this._popup.open(true);
    }
}
