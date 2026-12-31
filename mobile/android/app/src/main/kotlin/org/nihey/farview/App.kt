package org.nihey.farview

import androidx.activity.compose.BackHandler
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import kotlinx.coroutines.delay

private sealed interface Place {
    data object List : Place
    data object Overview : Place
    data object Scan : Place
    data class Edit(val computer: Computer?) : Place
    data class Watch(val id: String, val monitor: Int = 1) : Place
    data class HubWatch(val target: HubTarget) : Place
}

@Composable
fun App(store: Computers, visible: Boolean) {
    var computers by remember { mutableStateOf(store.load()) }
    var hub by remember { mutableStateOf(store.loadHub()) }
    var hubTargets by remember { mutableStateOf<List<HubTarget>>(emptyList()) }
    var place by remember { mutableStateOf<Place>(Place.List) }
    val toList = { place = Place.List }

    val hubClient = remember(hub) {
        val current = hub ?: return@remember null
        val token = store.tokenOf(current) ?: return@remember null
        HubClient(current, token)
    }

    LaunchedEffect(hubClient, visible) {
        if (hubClient == null || !visible) return@LaunchedEffect
        while (true) {
            hubClient.fetchTargets()?.let { hubTargets = it }
            delay(8_000L)
        }
    }

    // Extra screens seen by the hub that are not already paired directly via RDP.
    val directNames = remember(computers) { computers.map { it.name.lowercase() }.toSet() }
    val extraHubTargets = remember(hubTargets, directNames) {
        hubTargets.filter { it.protocol != "rdp" || it.name.lowercase() !in directNames }
    }
    val statsByName = remember(hubTargets) {
        hubTargets.associate { it.name.lowercase() to it.stats }
    }

    when (val here = place) {
        Place.List -> ComputersScreen(
            computers = computers,
            extraHubTargets = extraHubTargets,
            statsByName = statsByName,
            hubName = hub?.name,
            visible = visible,
            open = { place = Place.Watch(it.id) },
            openHub = { place = Place.HubWatch(it) },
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
                    hubClient = hubClient,
                    extraHubTargets = extraHubTargets,
                    statsByName = statsByName,
                    passwordOf = store::passwordOf,
                    open = { computer, monitor -> place = Place.Watch(computer.id, monitor) },
                    openHub = { target -> place = Place.HubWatch(target) },
                    back = toList,
                )
            }
        }

        Place.Scan -> {
            BackHandler(onBack = toList)
            ScanScreen(
                visible,
                found = { payload ->
                    var updated = computers
                    for (pairing in payload.computers) {
                        updated = store.save(pairing.asComputer(updated), pairing.password)
                    }
                    computers = updated
                    payload.hub?.let { hub = store.saveHub(it) }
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

        is Place.HubWatch -> {
            BackHandler(onBack = toList)
            val client = hubClient
            if (visible && client != null) {
                val liveTarget = hubTargets.firstOrNull { it.id == here.target.id } ?: here.target
                HubWatchScreen(
                    client = client,
                    target = liveTarget,
                    stats = liveTarget.stats,
                    close = toList,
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
