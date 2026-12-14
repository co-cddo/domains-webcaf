(function () {
    'use strict'

    function initStepNav(nav) {
        var steps = Array.from(nav.querySelectorAll('.js-step'))
        var controls = nav.querySelector('.app-step-nav__controls')
        var showText = nav.dataset.showText || 'Show'
        var hideText = nav.dataset.hideText || 'Hide'
        var showAllText = nav.dataset.showAllText || 'Show all steps'
        var hideAllText = nav.dataset.hideAllText || 'Hide all steps'
        var showAllButton

        if (!steps.length || !controls) return

        function setStepShown(step, isShown) {
            var panel = step.querySelector('.js-panel')
            var button = step.querySelector('.js-step-title-button')

            step.classList.toggle('step-is-shown', isShown)
            panel.classList.toggle('js-hidden', !isShown)
            button.setAttribute('aria-expanded', String(isShown))
            step.querySelector('.js-toggle-link-text').textContent = isShown ? hideText : showText
            step.querySelector('.js-toggle-link-icon')
                .classList.toggle('app-step-nav__chevron--down', !isShown)
        }

        function updateShowAllButton() {
            var allShown = steps.every(function (step) {
                return step.classList.contains('step-is-shown')
            })

            showAllButton.setAttribute('aria-expanded', String(allShown))
            showAllButton.querySelector('.js-step-controls-button-text').textContent = allShown ? hideAllText : showAllText
            showAllButton.querySelector('.js-step-controls-button-icon')
                .classList.toggle('app-step-nav__chevron--down', !allShown)
        }

        steps.forEach(function (step) {
            var button = step.querySelector('.js-step-title-button')
            var isShown = step.classList.contains('step-is-shown')
            setStepShown(step, isShown)

            button.addEventListener('click', function () {
                setStepShown(step, !step.classList.contains('step-is-shown'))
                updateShowAllButton()
            })
        })

        showAllButton = document.createElement('button')
        showAllButton.className = 'app-step-nav__button app-step-nav__button--controls'
        showAllButton.type = 'button'
        showAllButton.setAttribute('aria-controls', steps.map(function (step) {
            return step.querySelector('.js-panel').id
        }).join(' '))
        showAllButton.innerHTML = '<span class="app-step-nav__chevron app-step-nav__chevron--down js-step-controls-button-icon"></span>' + '<span class="app-step-nav__button-text app-step-nav__button-text--all js-step-controls-button-text"></span>'

        showAllButton.addEventListener('click', function () {
            var showAll = steps.some(function (step) {
                return !step.classList.contains('step-is-shown')
            })

            steps.forEach(function (step) {
                setStepShown(step, showAll)
            })
            updateShowAllButton()
        })

        controls.appendChild(showAllButton)
        updateShowAllButton()
        nav.classList.add('app-step-nav--active')
    }

    function init() {
        document.querySelectorAll('#step-by-step-navigation').forEach(initStepNav)
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init)
    } else {
        init()
    }
})()
