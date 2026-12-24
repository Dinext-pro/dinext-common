const api = '/api/method/dinext_common.checklists.api.'
const menuItem = '[data-dinext-checklist-menu]'
const tab = '[role="tab"][data-fieldname="dinext_checklist_tab"]'
const editor = '.dinext-checklist-editor:visible'
const summaryStatus = editor + ' .dinext-checklist-summary .indicator-pill'
const visibleStatusField = '[data-fieldname="dinext_checklist_status"]:visible'

describe('Document checklists', () => {
  let fixture
  let route

  before(() => {
    cy.task('checklistSeed').then(data => {
      fixture = data
      route = '/app/' + fixture.doctype.toLowerCase().replaceAll(' ', '-') + '/'
      cy.task('checklistSample', [fixture.doctype, fixture.sample])
    })
  })

  after(() => {
    if (fixture) cy.task('checklistCleanup', fixture.doctype)
  })

  beforeEach(() => cy.login())

  const open = name => cy.openDesk(route + encodeURIComponent(name) + '?_lang=en')
  const first = () => open(fixture.first)
  const second = () => open(fixture.second)
  const sample = () => open(fixture.sample)
  const icon = label => `button[aria-label=${JSON.stringify(label)}]`
  const prompt = () => cy.get('.modal:visible').last()
  const detail = (name = fixture.first) => cy.request({
    url: api + 'detail', qs: { doctype: fixture.doctype, name },
  }).its('body.message')
  const save = () => {
    cy.intercept('POST', '**/api/method/frappe.desk.form.save.savedocs*').as('saved')
    cy.scrollTo('top', { ensureScrollable: false })
    cy.window().its('cur_frm.page.btn_primary').should('contain.text', 'Save').should('be.visible').click()
    cy.wait('@saved').its('response.statusCode').should('eq', 200)
  }
  const add = (title, viaMenu = true) => {
    if (viaMenu) {
      cy.get('.menu-btn-group button[data-toggle="dropdown"]:visible').scrollIntoView().click()
      cy.contains(menuItem, 'Add Checklist').click()
    } else {
      cy.get(editor).find(icon('Add Checklist')).click()
    }
    prompt().find('input[data-fieldname="title"]').type(title).should('have.value', title)
    prompt().find('.modal-footer .btn-primary').click()
    cy.contains(editor + ' summary', title).should('be.visible')
  }

  it('offers the creation menu on a saved record and keeps the unused tab hidden', () => {
    first()
    cy.get(menuItem).should('contain.text', 'Add Checklist')
    cy.get(tab).should('not.be.visible')
    cy.window().its('cur_frm.fields_dict.subject.tab.df.fieldname').should('eq', 'details_tab')
    cy.window().its('cur_frm.fields_dict.stage.tab.df.fieldname').should('eq', 'workflow_tab')
    cy.window().then(win => win.frappe.new_doc(fixture.doctype))
    cy.window().should(win => expect(Boolean(win.cur_frm.is_new())).to.eq(true))
    cy.get(menuItem).should('not.exist')
  })

  it('adds a list using the document menu and displays its status beside progress', () => {
    first()
    add('Release QA')
    cy.get(visibleStatusField).should('not.exist')
    cy.get(summaryStatus).should('have.length', 1).and('have.text', 'Not Started')
    save()
    detail().its('lists.0.title').should('eq', 'Release QA')
  })

  it('keeps the checklist tab limited to the record that has lists', () => {
    sample()
    cy.get(tab).should('be.visible')
    second()
    cy.get(tab).should('not.be.visible')
    detail(fixture.second).its('lists').should('have.length', 0)
  })

  it('uses the saved progress when the completion column is hidden', () => {
    cy.intercept('GET', '**/api/method/dinext_common.checklists.api.detail*', request => {
      if (request.query.name !== fixture.sample) return
      request.continue(response => {
        const checklist = response.body.message
        checklist.fields = checklist.fields.filter(field => field.fieldname !== 'completed')
        for (const item of checklist.items) delete item.completed
      })
    })
    sample()
    cy.get(tab).click()
    cy.get(visibleStatusField).should('not.exist')
    cy.get(summaryStatus).should('have.length', 1).and('have.text', 'In Progress')
    cy.get(editor).find('progress').should('have.attr', 'value', '2').and('have.attr', 'max', '3')
    cy.contains(editor + ' summary', /^Release · 1\/2$/).should('be.visible')
    cy.get(editor).find('[data-fieldname="completed"]').should('not.exist')
  })

  it('keeps a plain DocType Layout intact and adds the tab only on the record with lists', () => {
    const openLayout = name => cy.openDesk('/app/' + fixture.layout + '/' + encodeURIComponent(name) + '?_lang=en')

    openLayout(fixture.sample)
    cy.get(tab).should('be.visible')
    cy.get('.form-layout:visible [data-fieldname="subject"] input').should('be.visible')
    cy.get(tab).click()
    cy.contains(editor + ' summary', /^Release ·/).should('be.visible')
    cy.get(visibleStatusField).should('not.exist')
    cy.get(summaryStatus).should('have.length', 1).and('have.text', 'In Progress')
    cy.get('[role="tab"][data-fieldname="__details"]:visible').click()
    cy.get('.form-layout:visible [data-fieldname="subject"] input').should('be.visible')

    openLayout(fixture.second)
    cy.get(menuItem).should('contain.text', 'Add Checklist')
    cy.get(tab).should('not.exist')
    cy.get('.form-layout:visible [data-fieldname="subject"] input').should('be.visible')
  })

  it('ignores checklist details that arrive after switching records', () => {
    let release
    second()
    cy.get(menuItem).should('contain.text', 'Add Checklist')
    cy.intercept('GET', '**/api/method/dinext_common.checklists.api.detail*', request => {
      if (request.query.name !== fixture.sample) return
      request.alias = 'previousChecklist'
      return new Cypress.Promise(resolve => {
        release = resolve
      }).then(() => request.continue())
    })
    cy.window().then(win => { win.frappe.set_route('Form', fixture.doctype, fixture.sample) })
    cy.wrap(null).should(() => expect(release).to.be.a('function'))
    cy.window().then(win => { win.frappe.set_route('Form', fixture.doctype, fixture.second) })
    cy.window().its('cur_frm.docname').should('eq', fixture.second)
    cy.get(menuItem).should('contain.text', 'Add Checklist')
    cy.then(() => release())
    cy.wait('@previousChecklist').its('response.statusCode').should('eq', 200)
    cy.get(tab).should('not.be.visible')
    cy.get(editor).should('not.exist')
  })

  it('shows the checklist menu and tab while the editor assets are pending', () => {
    let release
    cy.intercept('GET', '**/assets/dinext_common/js/checklists.js*', request => {
      return new Cypress.Promise(resolve => {
        release = resolve
      }).then(() => request.continue())
    }).as('editorScript')
    sample()
    cy.get(menuItem).should('contain.text', 'Add Checklist')
    cy.get(tab).should('be.visible')
    cy.get(tab).click()
    cy.contains('.form-layout:visible [role="status"]', 'Loading Checklists').should('be.visible')
    cy.then(() => release())
    cy.wait('@editorScript').its('response.statusCode').should('eq', 200)
    cy.get(tab).click()
    cy.contains(editor + ' summary', /^Release ·/).should('be.visible')
  })

  it('leaves the document usable and retries a failed editor download', () => {
    cy.intercept({ method: 'GET', url: '**/assets/dinext_common/js/checklists.js*', times: 1 }, {
      statusCode: 503,
    }).as('failedEditorScript')
    sample()
    cy.get(menuItem).should('contain.text', 'Add Checklist')
    cy.wait('@failedEditorScript')
    cy.window().its('cur_frm.fields_dict.subject.tab.df.fieldname').should('eq', 'details_tab')
    cy.get(tab).click()
    cy.contains('.form-layout:visible [role="alert"]', 'Checklists could not be loaded.').should('be.visible')
    cy.get('.form-layout:visible').find(icon('Retry')).click()
    cy.contains(editor + ' summary', /^Release ·/).should('be.visible')
  })

  it('offers history and read-only lists on a cancelled record', () => {
    open(fixture.cancelled)
    cy.get(menuItem).should('contain.text', 'Checklist History').and('not.contain.text', 'Add Checklist')
    cy.get(tab).click()
    cy.contains(editor + ' summary', /^Release ·/).should('be.visible')
    cy.get(editor).find(icon('Rename Checklist') + ', .grid-add-row:visible').should('not.exist')
    for (const theme of ['light', 'dark']) {
      cy.window().then(win => win.frappe.ui.set_theme(theme))
      cy.get('html').should('have.attr', 'data-theme', theme)
      cy.get(editor).find('.btn-open-row').should('not.exist')
      cy.get(editor).find('details[open] .grid-body [data-fieldname="completed"] input').should('have.length', 2)
      cy.get(editor).find('input[type="checkbox"]').each(input => expect(input).to.be.disabled)
    }
  })

  it('makes more than one named list available on the same document', () => {
    sample()
    cy.get(tab).click()
    add('Access QA', false)
    save()
    detail(fixture.sample).its('lists').should((lists) => {
      expect(lists.map(list => list.title)).to.include.members(['Release', 'Access QA'])
    })
  })

  it('edits item cells inline and updates completion and progress before save', () => {
    sample()
    cy.get(tab).click()
    cy.get(summaryStatus).should('have.text', 'In Progress')
    const row = () => cy.get(editor).find('details').first().find('.grid-body .grid-row').eq(1)
    row().find('.btn-open-row').should('be.visible')
    row().find('[data-fieldname="subject"] .static-area').click()
    row().find('textarea[data-fieldname="subject"]:visible')
      .should('have.value', 'Sign acceptance').clear().type('Review evidence').blur()
    row().find('input[data-fieldname="completed"]:visible').should('be.enabled').check()
    row().should('have.class', 'dinext-checklist-completed')
    cy.get(editor).find('progress').should('have.attr', 'value', '3').and('have.attr', 'max', '3')
    cy.get(visibleStatusField).should('not.exist')
    cy.get(summaryStatus).should('have.length', 1).and('have.text', 'Completed')
    cy.get('.modal:visible').should('not.exist')
    save()
    detail(fixture.sample).its('summary').should('include', { done: 3, status: 'Completed' })
    detail(fixture.sample).its('items').should(items => {
      expect(items.some(item => item.subject === 'Review evidence' && item.completed === 1)).to.equal(true)
    })
  })

  it('adds and removes rows through accessible native grid icons', () => {
    second()
    add('Temporary QA')
    cy.get(editor).find('.grid-add-row').should('have.attr', 'aria-label', 'Add Row').click()
    const row = () => cy.get(editor).find('.grid-body .grid-row').first()
    row().find('textarea[data-fieldname="subject"]').should('be.focused').type('Temporary item').blur()
    row().find('input.grid-row-check').check()
    cy.get(editor).find('.grid-remove-rows').should('have.attr', 'aria-label', 'Delete').click()
    cy.get(editor).find('.grid-body .grid-row').should('not.exist')
  })

  it('keeps staged edits local until the user saves', () => {
    second()
    add('Unsaved QA')
    detail(fixture.second).its('lists').should((lists) => {
      expect(lists.some(row => row.title === 'Unsaved QA')).to.eq(false)
    })
  })

  it('copies items from a selected template', () => {
    second()
    cy.get('.menu-btn-group button[data-toggle="dropdown"]:visible').scrollIntoView().click()
    cy.contains(menuItem, 'Add Checklist').click()
    prompt().find('select[data-fieldname="template"]').select(fixture.template)
    prompt().find('input[data-fieldname="title"]').should('have.value', fixture.template)
    prompt().find('.modal-footer .btn-primary').click()
    cy.contains(editor + ' summary', fixture.template).should('be.visible')
    save()
    detail(fixture.second).its('items').should((items) => {
      expect(items.map(row => row.subject)).to.deep.equal(['Collect files', 'Sign acceptance'])
    })
  })

  it('collapses and expands independent named sections', () => {
    sample()
    cy.get(tab).click()
    cy.contains(editor + ' summary', /^Access ·/).click()
    cy.contains(editor + ' summary', /^Access ·/).parent().should('have.attr', 'open')
    cy.contains(editor + ' summary', /^Access ·/).click()
    cy.contains(editor + ' summary', /^Access ·/).parent().should('not.have.attr', 'open')
  })

  it('shows a single status, progress, item strikethrough and icon actions in both themes', () => {
    sample()
    cy.get(tab).click()
    cy.get(editor).find('progress').scrollIntoView({ offset: { top: -285, left: 0 } })
    for (const theme of ['light', 'dark']) {
      cy.window().then(win => win.frappe.ui.set_theme(theme))
      cy.get('html').should('have.attr', 'data-theme', theme)
      cy.get(visibleStatusField).should('not.exist')
      cy.get(summaryStatus).should('have.length', 1).and('be.visible')
      cy.get(editor).find('progress').should('be.visible')
      cy.get(editor).find('.dinext-checklist-completed [data-fieldname="subject"] .static-area:visible')
        .first().should('have.css', 'text-decoration-line', 'line-through')
      cy.get(editor).find('.dinext-checklist-icon:visible').should($buttons => {
        expect($buttons.length).to.be.greaterThan(2)
        for (const button of $buttons) {
          expect(button.textContent.trim()).to.equal('')
          expect(button.getAttribute('title')).to.equal(button.getAttribute('aria-label'))
          expect(button.querySelector('svg').getBBox().width).to.be.greaterThan(0)
        }
      })
      cy.screenshot(`desk-checklists-${theme}`, { capture: 'viewport' })
    }
  })

  it('shows routine merge alerts only while the Desk form is active', () => {
    sample()
    let frm
    let feedback
    let showAlert
    const serverChange = { applied_server: ['dinext_checklist_items'] }

    cy.window().then(win => win.frappe.require('form-conflict-merge.bundle.js'))
    cy.window().should(win => {
      const form = win.cur_frm
      expect(form?.docname).to.equal(fixture.sample)
      const wrapper = win.$(form.wrapper)
      expect(wrapper.is(':visible')).to.equal(true)
      expect(wrapper.closest('.page-container')[0]).to.equal(win.frappe.container.page)
    }).then(win => {
      frm = win.cur_frm
      feedback = win.dinext_common.formConflictMerge.__internals.UiFeedback
      showAlert = cy.stub(win.frappe, 'show_alert')
      feedback.show_realtime_alert({}, frm)
      feedback.show_applied_alert(frm, serverChange)
      expect(showAlert.args.map(args => args[0].indicator)).to.deep.equal(['orange', 'orange'])
      showAlert.resetHistory()
      win.frappe.set_route('List', fixture.doctype, 'List')
    })
    cy.window().should(win => {
      expect(win.frappe.get_route()[0]).to.equal('List')
      expect(win.$(frm.wrapper).is(':visible')).to.equal(false)
    }).then(() => {
      feedback.show_realtime_alert({}, frm)
      feedback.show_applied_alert(frm, serverChange)
      expect(showAlert).not.to.have.been.called
      feedback.show_applied_alert(frm, { applied_conflicts: ['dinext_checklist_items'] })
      expect(showAlert.firstCall.args[0].indicator).to.equal('red')
    })
  })

  it('keeps history available after deleting all lists', () => {
    sample()
    detail(fixture.sample).then(state => cy.call('dinext_common.checklists.api.save', {
      doctype: fixture.doctype, name: fixture.sample, expected_modified: state.modified,
      data: { lists: [], items: [] },
    }))
    sample()
    cy.get(tab).should('not.be.visible')
    cy.get('.menu-btn-group button[data-toggle="dropdown"]:visible').scrollIntoView().click()
    cy.contains(menuItem, 'Checklist History').click()
    prompt().find('.dinext-checklist-history').should('contain.text', 'Collect files')
  })
})
