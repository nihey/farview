package org.nihey.farview

import androidx.activity.compose.BackHandler
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue

private sealed interface Place {
    data object List : Place
    data object Overview : Place
    data object Scan : Place
    data class Edit(val computer: Computer?) : Place
    data class Watch(val id: String, val monitor: Int = 1) : Place
}

@Composable
fun App(store: Computers, visible: Boolean) {
    var computers by remember { mutableStateOf(store.load()) }
    var place by remember { mutableStateOf<Place>(Place.List) }
    val toList = { place = Place.List }

    when (val here = place) {
        Place.List -> ComputersScreen(
            computers,
            visible,
            open = { place = Place.Watch(it.id) },
            edit = { place = Place.Edit(it) },
            overview = { place = Place.Overview },
            scan = { place = Place.Scan },
            typeIn = { place = Place.Edit(null) },
        )

        Place.Overview -> {
            BackHandler(onBack = toList)
            if (visible) {
                OverviewScreen(
                    computers = computers,
                    passwordOf = store::passwordOf,
                    open = { computer, monitor -> place = Place.Watch(computer.id, monitor) },
                    back = toList,
                )
            }
        }

        Place.Scan -> {
            BackHandler(onBack = toList)
            ScanScreen(
                visible,
                found = { pairings ->
                    var updated = computers
                    for (pairing in pairings) {
                        updated = store.save(pairing.asComputer(updated), pairing.password)
                    }
                    computers = updated
                    toList()
                },
                typeIn = { place = Place.Edit(null) },
                back = toList,
            )
        }

        is Place.Edit -> {
            BackHandler(onBack = toList)
            EditScreen(
                here.computer,
                save = { computer, password ->
                    computers = store.save(computer, password)
                    toList()
                },
                remove = {
                    computers = store.remove(it)
                    toList()
                },
                back = toList,
            )
        }

        is Place.Watch -> {
            val computer = computers.first { it.id == here.id }
            if (visible) {
                WatchScreen(
                    computer,
                    password = remember(computer.sealedPassword) { store.passwordOf(computer) },
                    accepted = { computers = store.save(computer.copy(certificate = it)) },
                    edit = { place = Place.Edit(computer) },
                    close = toList,
                    initialMonitor = here.monitor,
                )
            }
        }
    }
}

/** Scanning a computer again updates it. */
private fun Pairing.asComputer(known: List<Computer>): Computer {
    val same = known.find { it.port == port && it.hosts.any(hosts::contains) }
    val fresh = Computer(
        name = name,
        hosts = hosts,
        username = username,
        port = port,
        keyboard = keyboard?.takeIf { it in LAYOUTS } ?: layoutFor(java.util.Locale.getDefault().country),
        monitors = monitors,
        certificate = certificate,
        fps = fps ?: same?.fps,
    )
    return if (same == null) fresh else fresh.copy(id = same.id)
}
