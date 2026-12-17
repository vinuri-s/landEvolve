// Location preview map. The page's <body> carries the point to centre on
// (data-latitude / data-longitude). Python calls setGeoJsonLayer,
// removeGeoJsonLayer and toggle3D through runJavaScript, so they stay global.
var map;
var is3D = false;
var centerMarker = null;
var drainageMarkers = [];
var siteLabels = [];

window.onload = function() {
    if (typeof maplibregl === 'undefined') {
        console.error('MapLibre failed to load!');
        return;
    }

    var center = [
        parseFloat(document.body.dataset.longitude),
        parseFloat(document.body.dataset.latitude)
    ];

    map = new maplibregl.Map({
        container: 'map',
        style: {
            'version': 8,
            'sources': {
                'esri-imagery': {
                    'type': 'raster',
                    'tiles': [
                        'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}'
                    ],
                    'tileSize': 256,
                    'attribution': 'Tiles &copy; Esri'
                },
                // Terrarium-encoded DEM so the 3D view shows real
                // relief instead of a flat, tilted image.
                'terrain-dem': {
                    'type': 'raster-dem',
                    'tiles': [
                        'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png'
                    ],
                    'tileSize': 256,
                    'encoding': 'terrarium',
                    'maxzoom': 15,
                    'attribution': 'Elevation &copy; Mapzen / AWS'
                }
            },
            'layers': [{
                'id': 'satellite',
                'type': 'raster',
                'source': 'esri-imagery',
                'minzoom': 0,
                'maxzoom': 22
            }]
        },
        center: center,
        zoom: 14,
        pitch: 0,
        dragPitch: true // re-enable manual right-click pitch
    });

    // Add zoom and rotation controls to the map.
    map.addControl(new maplibregl.NavigationControl({
        visualizePitch: true // enable 3D compass behavior
    }));

    // Add a marker
    centerMarker = new maplibregl.Marker()
        .setLngLat(center)
        .addTo(map);
};

// Where water leaves the area ("outlet" / "exit") and where rivers flow in
// from outside ("inflow"), each with a short label. Replaces any earlier
// markers; hides the plain centre pin while they show, so it isn't taken for
// the outlet. fitBounds {south, west, north, east} zooms to the whole DEM.
function setDrainageMarkers(markers, fitBounds) {
    if (!map) return;
    drainageMarkers.forEach(function(m) { m.remove(); });
    drainageMarkers = [];
    (markers || []).forEach(function(m) {
        var el = document.createElement('div');
        el.className = 'drain-marker drain-' + m.kind;
        var icon = document.createElement('span');
        icon.className = 'drain-icon';
        icon.textContent = m.kind === 'inflow' ? '\u25B2' : '\u25BC';
        var label = document.createElement('span');
        label.className = 'drain-label';
        label.textContent = m.label;
        el.appendChild(icon);
        el.appendChild(label);
        drainageMarkers.push(new maplibregl.Marker({ element: el, anchor: 'left', offset: [-9, 0] })
            .setLngLat([m.lng, m.lat]).addTo(map));
    });
    if (centerMarker) {
        if (drainageMarkers.length) centerMarker.remove();
        else centerMarker.addTo(map);
    }
    if (fitBounds) {
        map.fitBounds([[fitBounds.west, fitBounds.south], [fitBounds.east, fitBounds.north]],
                      { padding: 50, duration: 0 });
    }
}

function toggle3D() {
    if (!map) return;
    is3D = !is3D;
    var btn = document.getElementById('toggle-3d-btn');

    if (is3D) {
        // Enable real terrain relief (modest exaggeration so hills
        // look natural rather than spiky).
        map.setTerrain({ 'source': 'terrain-dem', 'exaggeration': 1.3 });
        map.easeTo({pitch: 60, bearing: map.getBearing() || -30, duration: 1000});
        btn.innerHTML = '<i class="fas fa-map"></i> 2D View';
    } else {
        map.setTerrain(null);
        map.easeTo({pitch: 0, bearing: 0, duration: 1000});
        btn.innerHTML = '<i class="fas fa-cube"></i> 3D View';
    }
}

function _boundsOfGeoJson(geoJsonData) {
    // Walk all coordinates and return [[minLng,minLat],[maxLng,maxLat]].
    var minLng = Infinity, minLat = Infinity, maxLng = -Infinity, maxLat = -Infinity;
    function visit(c) {
        if (typeof c[0] === 'number' && typeof c[1] === 'number') {
            minLng = Math.min(minLng, c[0]); maxLng = Math.max(maxLng, c[0]);
            minLat = Math.min(minLat, c[1]); maxLat = Math.max(maxLat, c[1]);
        } else { for (var i = 0; i < c.length; i++) visit(c[i]); }
    }
    var feats = geoJsonData.features || [geoJsonData];
    for (var f = 0; f < feats.length; f++) {
        var g = feats[f].geometry || feats[f];
        if (g && g.coordinates) visit(g.coordinates);
    }
    if (!isFinite(minLng)) return null;
    return [[minLng, minLat], [maxLng, maxLat]];
}

function setGeoJsonLayer(layerId, geoJsonData, color, fillColor, fillOpacity, fitBounds) {
    if (!map) return;
    if (map.getSource(layerId)) {
        map.getSource(layerId).setData(geoJsonData);
    } else {
        map.addSource(layerId, { 'type': 'geojson', 'data': geoJsonData });
        map.addLayer({
            'id': layerId + '-fill',
            'type': 'fill',
            'source': layerId,
            'paint': {
                'fill-color': fillColor || color,
                'fill-opacity': fillOpacity !== undefined ? fillOpacity : 0.1
            }
        });
        map.addLayer({
            'id': layerId + '-line',
            'type': 'line',
            'source': layerId,
            'paint': {
                'line-color': color,
                'line-width': 4,
                'line-opacity': 1.0
            }
        });
    }
    // Pan/zoom to the overlay so the user actually sees where it
    // landed. Small features (e.g. a 30 m archaeological ring inside
    // a ~750 m DEM) are otherwise an invisible speck at DEM zoom, so
    // allow zooming in close.
    if (fitBounds) {
        var b = _boundsOfGeoJson(geoJsonData);
        if (b) map.fitBounds(b, { padding: 80, maxZoom: 19, duration: 800 });
    }
}

// Each site's name on the map, at a point inside the site. `labels` is a
// list of {lng, lat, name}; an empty list removes them.
function setSiteLabels(labels) {
    if (!map) return;
    siteLabels.forEach(function(m) { m.remove(); });
    siteLabels = [];
    (labels || []).forEach(function(l) {
        var el = document.createElement('div');
        el.className = 'site-label';
        el.textContent = l.name;
        siteLabels.push(new maplibregl.Marker({ element: el, anchor: 'center' })
            .setLngLat([l.lng, l.lat]).addTo(map));
    });
}

function removeGeoJsonLayer(layerId) {
    if (!map) return;
    if (map.getLayer(layerId + '-line')) map.removeLayer(layerId + '-line');
    if (map.getLayer(layerId + '-fill')) map.removeLayer(layerId + '-fill');
    if (map.getSource(layerId)) map.removeSource(layerId);
}
