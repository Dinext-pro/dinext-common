const api = '/api/method/dinext_common.checklists.api.'
const menuItem = '[data-dinext-checklist-menu]'
const tab = '[role="tab"][data-fieldname="dinext_checklist_tab"]'
const editor = '.dinext-checklist-editor:visible'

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
  const prompt = () => cy.get('.modal:visible').last()
  const detail = (name = fixture.first) => cy.request({
    url: api + 'detail', qs: { doctype: fixture.doctype, name },
  }).its('body.message')
  const save = () => {
    cy.intercept('POST', '**/api/method/frappe.desk.form.save.savedocs*').as('saved')
    cy.scrollTo('top')
    cy.window().its('cur_frm.page.btn_primary').should('contain.text', 'Save').should('be.visible').click()
    cy.wait('@saved').its('response.statusCode').should('eq', 200)
  }
  const add = (title, viaMenu = true) => {
    if (viaMenu) {
      cy.get('.menu-btn-group button[data-toggle="dropdown"]:visible').scrollIntoView().click()
      cy.contains(menuItem, 'Add Checklist').click()
    } else {
      cy.contains(editor + ' button', 'Add Checklist').click()
    }
    prompt().find('input[data-fieldname="title"]').type(title).should('have.value', title)
    prompt().find('.modal-footer .btn-primary').click()
    cy.contains(editor + ' summary', title).should('be.visible')
  }

  it('offers the creation menu on a saved record and keeps the unused tab hidden', () => {
    first()
    cy.get(menuItem).should('contain.text', 'Add Checklist')
    cy.get(tab).should('not.be.visible')
    cy.window().then(win => win.frappe.new_doc(fixture.doctype))
    cy.window().should(win => expect(Boolean(win.cur_frm.is_new())).to.eq(true))
    cy.get(menuItem).should('not.exist')
  })

  it('adds a list using the document menu and displays the separate status field', () => {
    first()
    add('Release QA')
    cy.get('[data-fieldname="dinext_checklist_status"]:visible').should('contain.text', 'Checklist Status')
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

  it('makes more than one named list available on the same document', () => {
    sample()
    cy.get(tab).click()
    add('Access QA', false)
    save()
    detail(fixture.sample).its('lists').should((lists) => {
      expect(lists.map(list => list.title)).to.include.members(['Release', 'Access QA'])
    })
  })

  it('edits checklist items through a native grid and refreshes the overall status', () => {
    sample()
    cy.get(tab).click()
    cy.contains(editor + ' details', 'Release').contains('button', 'Edit Checklist Items').click()
    prompt().find('.grid-row[data-idx="2"] .btn-open-row').click()
    prompt().find('textarea[data-fieldname="subject"]:visible').should('have.value', 'Sign acceptance')
    prompt().find('input[data-fieldname="completed"]:visible').check()
    prompt().find('.grid-collapse-row:visible').click()
    prompt().find('.modal-footer .btn-primary').click()
    save()
    detail(fixture.sample).its('summary.done').should('eq', 3)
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

  it('keeps the checklist editor visible when the user changes the theme', () => {
    sample()
    cy.get(tab).click()
    cy.window().then(win => win.frappe.ui.set_theme('light'))
    cy.get('html').should('have.attr', 'data-theme', 'light')
    cy.window().then(win => win.frappe.ui.set_theme('dark'))
    cy.get('html').should('have.attr', 'data-theme', 'dark')
    cy.get(editor).should('be.visible')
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
