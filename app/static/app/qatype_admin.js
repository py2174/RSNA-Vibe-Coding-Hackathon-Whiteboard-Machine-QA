// QA type admin form: show only the machines at the chosen site.
document.addEventListener('DOMContentLoaded', function () {
    var site = document.getElementById('id_site');
    var machine = document.getElementById('id_machine');
    if (!site || !machine) {
        return;
    }

    function filterMachines() {
        var siteId = site.value;
        Array.prototype.forEach.call(machine.options, function (opt) {
            // Keep the empty "---------" option and, when no site is chosen, every machine.
            var show = !opt.value || !siteId || opt.getAttribute('data-site') === siteId;
            opt.hidden = !show;
            opt.disabled = !show;
        });
        var current = machine.options[machine.selectedIndex];
        if (current && current.disabled) {
            machine.value = '';
        }
    }

    site.addEventListener('change', filterMachines);
    filterMachines();
});
