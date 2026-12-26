/* Ubicación: el GPS del teléfono funciona sin señal celular ni datos. */

export function distanceM(lat1, lng1, lat2, lng2) {
    const radius = 6371000;
    const rad = (value) => (value * Math.PI) / 180;
    const dLat = rad(lat2 - lat1);
    const dLng = rad(lng2 - lng1);
    const a = Math.sin(dLat / 2) ** 2 + Math.cos(rad(lat1)) * Math.cos(rad(lat2)) * Math.sin(dLng / 2) ** 2;
    return 2 * radius * Math.asin(Math.sqrt(a));
}

export function formatDistance(meters) {
    if (meters === null || meters === undefined || Number.isNaN(meters)) {
        return '';
    }
    return meters < 1000 ? Math.round(meters) + ' m' : (meters / 1000).toFixed(1) + ' km';
}

export function geolocationError(error) {
    if (!error) {
        return 'No se pudo obtener la ubicación.';
    }
    if (error.code === 1) {
        return 'La app no tiene permiso de ubicación. Actívelo en los ajustes del teléfono para este sitio.';
    }
    if (error.code === 2) {
        return 'El teléfono no pudo determinar la ubicación. Verifique que el GPS esté encendido.';
    }
    return 'El GPS está tardando. Acérquese a una entrada o a un sitio despejado.';
}

/* Sigue el GPS y se queda con la lectura más precisa.
 * onUpdate recibe { lat, lng, accuracy, timestamp } cada vez que mejora, u { error }.
 * Devuelve una función para detener el seguimiento. */
export function watchBestPosition(onUpdate) {
    if (!('geolocation' in navigator)) {
        onUpdate({ error: 'Este teléfono no ofrece ubicación al navegador.' });
        return () => {};
    }
    let best = null;
    const watchId = navigator.geolocation.watchPosition(
        (position) => {
            const reading = {
                lat: position.coords.latitude,
                lng: position.coords.longitude,
                accuracy: position.coords.accuracy,
                timestamp: position.timestamp,
            };
            if (!best || reading.accuracy <= best.accuracy) {
                best = reading;
                onUpdate(reading);
            }
        },
        (error) => {
            if (!best) {
                onUpdate({ error: geolocationError(error), code: error.code });
            }
        },
        { enableHighAccuracy: true, maximumAge: 0, timeout: 30000 },
    );
    return () => navigator.geolocation.clearWatch(watchId);
}
