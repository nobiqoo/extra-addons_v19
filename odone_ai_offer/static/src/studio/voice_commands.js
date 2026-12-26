/**
 * Comandos de voz que el estudio resuelve al instante, sin pasar por la IA:
 * deshacer, ir a una página, siguiente / anterior, descargar el PDF, agregar a la oferta, callar,
 * quitar la selección y salir del modo voz. Lo demás se envía al agente.
 */

const NUMBER_WORDS = {
    uno: 1, una: 1, primera: 1, dos: 2, segunda: 2, tres: 3, tercera: 3, cuatro: 4, cuarta: 4, cinco: 5,
    quinta: 5, seis: 6, sexta: 6, siete: 7, septima: 7, ocho: 8, octava: 8, nueve: 9, novena: 9, diez: 10,
    decima: 10, once: 11, doce: 12, trece: 13, catorce: 14, quince: 15, dieciseis: 16, diecisiete: 17,
    dieciocho: 18, diecinueve: 19, veinte: 20, veintiuno: 21, veintiuna: 21, veintidos: 22, veintitres: 23,
    veinticuatro: 24, veinticinco: 25, veintiseis: 26, veintisiete: 27, veintiocho: 28, veintinueve: 29,
    treinta: 30,
};

export function normalizeSpeech(text) {
    return (text || "")
        .toLowerCase()
        .normalize("NFD")
        .replace(/[̀-ͯ]/g, "")
        .replace(/[¿?¡!.,;:]/g, " ")
        .replace(/\s+/g, " ")
        .trim();
}

function toNumber(token) {
    if (/^\d+$/.test(token)) {
        return parseInt(token, 10);
    }
    return NUMBER_WORDS[token] || 0;
}

const WORDS = Object.keys(NUMBER_WORDS).sort((a, b) => b.length - a.length).join("|");
const GOTO_RX = new RegExp(
    `^(?:(?:ir|ve|vamos|vaya|muestrame|muestra|abre|lleva(?:me)?|pasa(?:me)?|salta)\\s+)?(?:a\\s+)?(?:la\\s+)?` +
    `(?:pagina|pag|hoja|diapositiva)\\s+(?:numero\\s+)?(\\d{1,3}|${WORDS}|ultima)$`
);

/**
 * Devuelve {type, page?} si el texto es un comando local, o null si hay que enviarlo al agente.
 * Solo se reconocen frases cortas y explícitas para no robarle instrucciones al agente
 * («en la página 8 quita…» va al agente; «ve a la página 8» es local).
 */
export function parseCommand(text, { pageCount = 0 } = {}) {
    const t = normalizeSpeech(text);
    if (!t || t.split(" ").length > 8) {
        return null;
    }
    if (/^(deshacer|deshaz|deshazlo|deshaga|deshagalo|devuelve(lo)?|revierte(lo)?)( (el )?(ultimo )?cambio)?$/.test(t)) {
        return { type: "undo" };
    }
    if (/^(para|detente|silencio|callate|calla|stop|basta|ya|espera)$/.test(t)) {
        return { type: "stop" };
    }
    if (/^(siguiente( pagina)?|pagina siguiente|la siguiente)$/.test(t)) {
        return { type: "next" };
    }
    if (/^(anterior|pagina anterior|la anterior|atras)$/.test(t)) {
        return { type: "prev" };
    }
    if (/^(descarga(r)?|baja(r)?|bajame|descargame) (el )?pdf$/.test(t)) {
        return { type: "pdf" };
    }
    if (/^(agrega(r|la)?|pasa(la)?|sube(la)?|lleva(la)?) (la oferta )?a la (oferta|cotizacion)$/.test(t)) {
        return { type: "apply" };
    }
    if (/^(quita|borra|limpia) (la )?seleccion$|^deseleccion(a|ar)$/.test(t)) {
        return { type: "clear_selection" };
    }
    if (/^(salir|sal|cerrar|cierra|terminar|termina)( del?)?( (el )?modo)?( (de )?voz| la conversacion)?$/.test(t)) {
        return { type: "exit" };
    }
    if (/^(?:(?:ir|ve|vamos|muestrame|muestra|abre|llevame|lleva|pasame|salta)\s+)?(?:a\s+)?(?:la\s+)?ultima( pagina| hoja)?$/.test(t)) {
        return pageCount ? { type: "goto", page: pageCount } : null;
    }
    if (/^(?:(?:ir|ve|vamos|muestrame|muestra|abre|llevame|lleva|pasame|salta)\s+)?(?:a\s+)?(?:la\s+)?(primera|portada)( pagina)?$/.test(t)) {
        return { type: "goto", page: 1 };
    }
    const m = t.match(GOTO_RX);
    if (m) {
        const page = m[1] === "ultima" ? pageCount : toNumber(m[1]);
        if (page) {
            return { type: "goto", page };
        }
    }
    return null;
}
