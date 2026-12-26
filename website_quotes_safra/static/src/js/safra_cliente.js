/* Reunión 13-nov (Safra): no todos los clientes tendrán usuario del portal.
   El asesor (grupo «Cotizar a nombre de un cliente») elige el cliente antes
   que nada: hasta elegirlo no se agregan persianas, y los precios y
   descuentos se calculan con ese cliente. Al elegirlo o cambiarlo se avisa
   con el evento «safra:cliente» para recalcular los precios. */
(function () {
    'use strict';

    function rpc(url, params) {
        return fetch(url, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ jsonrpc: '2.0', method: 'call', params: params || {} }),
        }).then(function (r) { return r.json(); }).then(function (d) {
            if (d.error) throw d.error;
            return d.result;
        });
    }

    function esc(s) {
        return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
        });
    }

    // En el cotizador, sin cliente no se agregan ni se editan persianas.
    function syncBloqueo(block) {
        var form = block.closest('form');
        var hidden = block.querySelector('#safra-cliente-id');
        var sinCliente = !(hidden && hidden.value);
        if (!form) return;
        form.classList.toggle('safra-sin-cliente', sinCliente);
        // «inert» bloquea también el teclado (no solo el clic).
        Array.prototype.forEach.call(form.children, function (el) {
            if (el === block || el.classList.contains('safra-cliente-aviso') || el.tagName === 'INPUT') return;
            el.inert = sinCliente;
        });
    }

    function init(block) {
        var hidden = block.querySelector('#safra-cliente-id');
        var input = block.querySelector('#safra-cliente-buscar');
        var menu = block.querySelector('.safra-cliente-menu');
        var elegido = input.value;
        var timer = null, seq = 0;

        function cerrar() { menu.classList.add('d-none'); }

        function elegir(id, nombre) {
            var cambio = hidden.value !== String(id);
            hidden.value = id;
            input.value = nombre;
            elegido = nombre;
            input.classList.remove('is-invalid');
            cerrar();
            syncBloqueo(block);
            if (cambio) document.dispatchEvent(new CustomEvent('safra:cliente', { detail: { id: id } }));
        }

        function buscar() {
            var mio = ++seq;
            rpc('/cotizador/ajax/clientes', { term: input.value }).then(function (lista) {
                if (mio !== seq) return;
                lista = lista || [];
                menu.innerHTML = lista.length ? lista.map(function (c) {
                    var extra = [c.vat, c.city].filter(Boolean).join(' · ');
                    return '<button type="button" class="safra-cliente-op" data-id="' + esc(c.id) + '" data-name="' +
                        esc(c.name) + '"><span>' + esc(c.name) + '</span>' +
                        (extra ? '<small>' + esc(extra) + '</small>' : '') + '</button>';
                }).join('') : '<div class="safra-cliente-vacio">No hay clientes con ese nombre o NIT.</div>';
                menu.classList.remove('d-none');
            }).catch(function () { cerrar(); });
        }

        input.addEventListener('input', function () {
            clearTimeout(timer);
            timer = setTimeout(buscar, 250);
        });
        input.addEventListener('focus', buscar);
        menu.addEventListener('mousedown', function (e) {
            var op = e.target.closest('.safra-cliente-op');
            if (!op) return;
            e.preventDefault();
            elegir(op.getAttribute('data-id'), op.getAttribute('data-name'));
        });
        // Al salir sin elegir de la lista vuelve el cliente que estaba.
        input.addEventListener('blur', function () {
            setTimeout(function () {
                cerrar();
                if (input.value !== elegido) input.value = elegido;
            }, 150);
        });
        var form = block.closest('form');
        if (form) form.addEventListener('submit', function (e) {
            if (hidden.value) return;
            e.preventDefault();
            e.stopImmediatePropagation();
            input.classList.add('is-invalid');
            input.focus();
            block.scrollIntoView({ behavior: 'smooth', block: 'center' });
        }, true);
        syncBloqueo(block);
    }

    // El paquete del frontend se carga después de la página: si ya cargó,
    // se arranca de una vez (como safra_despacho.js).
    function start() { document.querySelectorAll('.safra-cliente').forEach(init); }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
    else start();
})();
