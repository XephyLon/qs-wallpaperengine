// Run by test_incubator_patch.py. Counts how often a 1 ms timer gets its turn
// while an asynchronous Loader builds 8000 items next to a visible window.
import QtQuick
import Quickshell

ShellRoot {
    FloatingWindow {
        visible: true
        implicitWidth: 600
        implicitHeight: 400

        Component {
            id: heavy
            Item { Repeater { model: 8000; Rectangle { width: 2; height: 2 } } }
        }
        Timer {
            id: tick
            property int turns: 0
            interval: 1
            repeat: true
            onTriggered: turns++
        }
        Timer {
            interval: 500
            running: true
            onTriggered: { tick.start(); host.active = true }
        }
        Loader {
            id: host
            active: false
            asynchronous: true
            sourceComponent: heavy
            onLoaded: {
                console.warn("turns during the load:", tick.turns);
                Qt.quit();
            }
        }
    }
}
