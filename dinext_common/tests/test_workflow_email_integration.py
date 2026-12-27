import json
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import frappe
from dinext_common.tests import test_workflow_approval_integration as base
from dinext_common.workflow_approval import notifications, engine


class TestWorkflowEmailIntegration(base.TestWorkflowApprovalIntegration):
    workflow_name = '_Test State Email Integration'

    def setUp(self):
        super().setUp()
        role='_Test State Email Approver'
        if not frappe.db.exists('Role',role):
            frappe.get_doc({'doctype':'Role','role_name':role}).insert(ignore_permissions=True)
        user=frappe.get_doc('User',self.user)
        if role not in [row.role for row in user.roles]:
            user.append('roles',{'role':role});user.save(ignore_permissions=True)
        if not frappe.db.exists('Custom DocPerm',{'parent':'Issue','role':role,'permlevel':0}):
            frappe.get_doc({'doctype':'Custom DocPerm','parent':'Issue','role':role,'permlevel':0,'read':1,'write':1}).insert(ignore_permissions=True)
        workflow=frappe.get_doc('Workflow',self.workflow_name)
        for row in workflow.transitions:row.allowed=role
        workflow.save(ignore_permissions=True)
        frappe.clear_cache()

    def _profile(self, *, grouped=False, creator=False):
        workflow = frappe.get_doc('Workflow', self.workflow_name)
        workflow.send_email_alert = 1
        workflow.custom_group_workflow_action_emails = int(grouped)
        workflow.custom_group_interval_unit = 'Days'
        workflow.custom_group_interval_value = 1
        workflow.custom_group_send_times = '08:00, 17:00'
        workflow.custom_workflow_action_email_template = 'Dinext Workflow Action'
        for row in workflow.states:
            row.send_email = 1
        for row in workflow.transitions:
            row.send_email_to_creator = int(creator)
        workflow.save(ignore_permissions=True)
        return workflow

    def _source_and_task(self, *, owner=False):
        if owner:
            frappe.set_user(self.user)
        source=frappe.get_doc({'doctype':'Issue','subject':'State email integration','status':'Open'}).insert(ignore_permissions=True)
        frappe.set_user('Administrator')
        name=frappe.db.get_value('Workflow Task',{'reference_doctype':'Issue','reference_name':source.name,'approver':self.user,'status':'Working'},'name')
        self.assertTrue(name)
        return source,frappe.get_doc('Workflow Task',name)

    def test_current_creator_flag_controls_existing_task_and_retry(self):
        source, task=self._source_and_task(owner=True)
        self._profile(creator=False)
        with patch.object(notifications,'_sendmail_for_user') as send, patch.object(notifications,'_queued_delivery',return_value=False):
            notifications.send_immediate_notification(task.name)
            send.assert_not_called()
            self._profile(creator=True)
            notifications.send_immediate_notification(task.name)
            self.assertEqual(send.call_count,1)
            self.assertNotIn('sender', send.call_args.kwargs)
            self.assertNotIn('reply_to', send.call_args.kwargs)
            notifications.send_immediate_notification(task.name)
            self.assertEqual(send.call_count,1)

    def test_global_and_state_gates_are_rechecked(self):
        source,task=self._source_and_task()
        workflow=self._profile()
        workflow.states[0].send_email=0
        workflow.save(ignore_permissions=True)
        with patch.object(notifications,'_sendmail_for_user') as send:
            notifications.send_immediate_notification(task.name)
            send.assert_not_called()
        workflow.states[0].send_email=1
        workflow.send_email_alert=0
        workflow.save(ignore_permissions=True)
        with patch.object(notifications,'_sendmail_for_user') as send:
            notifications.send_immediate_notification(task.name)
            send.assert_not_called()

    def test_closed_task_does_not_send(self):
        source,task=self._source_and_task()
        self._profile()
        frappe.db.set_value('Workflow Task',task.name,'status','Cancelled',update_modified=False)
        with patch.object(notifications,'_sendmail_for_user') as send:
            notifications.send_immediate_notification(task.name)
            send.assert_not_called()

    def test_custom_email_renders_only_recipient_visible_fields(self):
        from frappe.custom.doctype.property_setter.property_setter import make_property_setter

        source, task = self._source_and_task()
        frappe.db.set_value('Issue', source.name, 'description', 'Private field value')
        make_property_setter('Issue', 'description', 'permlevel', 1, 'Int')
        workflow = self._profile()
        template = frappe.get_doc({
            'doctype': 'Email Template',
            'name': '_Test Recipient Scoped Template',
            'subject': '{{ subject }}',
            'use_html': 1,
            'response_html': '<p>{{ doc.subject }}: {{ doc.description or "Unavailable" }}</p>',
        }).insert(ignore_permissions=True)
        workflow.custom_workflow_action_email_template = template.name
        workflow.save(ignore_permissions=True)
        with patch.object(notifications, '_sendmail_for_user') as send:
            notifications.send_immediate_notification(task.name)

        generated = send.call_args.kwargs
        self.assertIn('State email integration', generated['subject'])
        self.assertIn('Unavailable', generated['args']['message'])
        self.assertNotIn('Private field value', generated['args']['message'])

    def test_pending_digest_stops_when_recipient_loses_document_access(self):
        from frappe.email.doctype.email_queue.email_queue import EmailQueue

        source, task = self._source_and_task()
        workflow = self._profile(grouped=True)
        action = notifications._workflow_action(task.name)
        notifications.send_digest(workflow, self.user, [action], datetime(2039, 1, 3, 5, tzinfo=timezone.utc))
        action.reload()
        queue_name = frappe.db.get_value('Email Queue', {'message_id': ('like', action.custom_delivery_key + '%')})
        self.assertTrue(queue_name)
        recipient_roles = frappe.get_roles(self.user)
        frappe.db.set_value('Custom DocPerm', {
            'parent': source.doctype, 'role': ('in', recipient_roles), 'permlevel': 0,
        }, {'read': 0, 'write': 0})
        frappe.clear_cache(doctype=source.doctype)
        self.assertFalse(notifications.recipient_can_read(task, source, self.user))

        with patch('dinext_common.workflow_approval.email_queue._committed_permissions', nullcontext), \
                patch.object(EmailQueue, 'send') as transport:
            frappe.get_doc('Email Queue', queue_name).send(force_send=True)

        transport.assert_not_called()
        self.assertEqual(frappe.db.get_value('Email Queue', queue_name, 'status'), 'Error')

    def _print_attachment(self, task):
        workflow = self._profile()
        workflow.custom_attach_document_pdf = 1
        workflow.save(ignore_permissions=True)
        frappe.db.set_single_value('Print Settings', 'send_print_as_pdf', 0)
        with patch.object(notifications, '_sendmail_for_user') as send:
            notifications.send_immediate_notification(task.name)
        attachment, = send.call_args.kwargs['attachments']
        return attachment['fcontent'].decode()

    def test_print_attachment_keeps_link_identifier_and_excludes_hidden_title(self):
        from frappe.custom.doctype.property_setter.property_setter import make_property_setter

        source, task = self._source_and_task()
        project = frappe.get_doc({
            'doctype': 'Project', 'name': 'qa-print-link-id', 'project_name': 'Private linked title',
        })
        project.db_insert()
        source.db_set('project', project.name)
        make_property_setter('Project', None, 'title_field', 'project_name', 'Data', for_doctype=True)
        make_property_setter('Project', None, 'show_title_field_in_link', 1, 'Check', for_doctype=True)
        make_property_setter('Project', 'project_name', 'permlevel', 1, 'Int')

        attachment = self._print_attachment(task)

        self.assertIn('qa-print-link-id', attachment)
        self.assertNotIn('Private linked title', attachment)

    def test_print_attachment_uses_standard_layout_in_place_of_custom_print_format(self):
        from frappe.custom.doctype.property_setter.property_setter import make_property_setter

        _source, task = self._source_and_task()
        custom = frappe.get_doc({
            'doctype': 'Print Format', 'name': '_Test Workflow Mail Custom Print', 'doc_type': 'Issue',
            'standard': 'No', 'custom_format': 1, 'html': '<p>Configured custom print body</p>',
        }).insert(ignore_permissions=True)
        make_property_setter('Issue', None, 'default_print_format', custom.name, 'Data', for_doctype=True)

        attachment = self._print_attachment(task)

        self.assertIn('State email integration', attachment)
        self.assertNotIn('Configured custom print body', attachment)

    def test_digest_repeats_next_slot_but_not_same_slot(self):
        source,task=self._source_and_task()
        workflow=self._profile(grouped=True)
        action=frappe.get_doc('Workflow Action',frappe.db.get_value('Workflow Action',{'custom_workflow_task':task.name},'name'))
        first=datetime(2039,1,3,5,0,tzinfo=timezone.utc)
        second=datetime(2039,1,3,14,0,tzinfo=timezone.utc)
        with patch.object(notifications,'_sendmail_for_user') as send, patch.object(notifications,'_queued_delivery',return_value=False):
            notifications.send_digest(workflow,self.user,[action],first,state='Open')
            self.assertEqual(send.call_count,1)
            notifications.send_digest(workflow,self.user,[action],first,state='Open')
            self.assertEqual(send.call_count,1)
            notifications.send_digest(workflow,self.user,[action],second,state='Open')
            self.assertEqual(send.call_count,2)

    def test_finished_transition_supplies_exact_entry_comment(self):
        source,task=self._source_and_task()
        frappe.set_user(task.approver)
        result=engine.cast_vote(task.name,transition_uuid=task.available_workflow_transitions[0].transition_uuid,
            comment='Correct this source only',request_id='email-entry-context')
        self.assertTrue(result['transitioned'],(result,frappe.flags.workflow_finalization_errors))
        next_name=frappe.db.get_value('Workflow Task',{'reference_name':source.name,'workflow_state':'Closed','status':'Working'},'name')
        self.assertTrue(next_name)
        manifest=json.loads(frappe.db.get_value('Workflow Task',next_name,'round_manifest'))
        self.assertEqual(manifest['entry_context']['comments'][0]['text'],'Correct this source only')
        self.assertEqual(manifest['entry_context']['round_id'],task.approval_round_id)

    def test_custom_template_is_preserved(self):
        from dinext_common.workflow_approval.metadata import ensure_workflow_approval_email_templates
        template=frappe.get_doc('Email Template','Dinext Workflow Correction')
        original={field:template.get(field) for field in ('subject','response_html')}
        try:
            template.subject='Customer-specific correction'
            template.response_html='<p>Keep my text</p>'
            template.save(ignore_permissions=True)
            ensure_workflow_approval_email_templates()
            self.assertEqual(frappe.db.get_value('Email Template',template.name,'subject'),'Customer-specific correction')
        finally:
            frappe.db.set_value('Email Template',template.name,original)

    def test_creator_flag_filters_digest_and_changes_before_next_slot(self):
        source,task=self._source_and_task(owner=True)
        workflow=self._profile(grouped=True,creator=False)
        action=frappe.get_doc('Workflow Action',frappe.db.get_value('Workflow Action',{'custom_workflow_task':task.name},'name'))
        first=datetime(2039,1,3,5,0,tzinfo=timezone.utc)
        second=datetime(2039,1,3,14,0,tzinfo=timezone.utc)
        with patch.object(notifications,'_sendmail_for_user') as send, patch.object(notifications,'_queued_delivery',return_value=False):
            notifications.send_digest(workflow,self.user,[action],first,state='Open')
            send.assert_not_called()
            workflow=self._profile(grouped=True,creator=True)
            notifications.send_digest(workflow,self.user,[action],first,state='Open')
            self.assertEqual(send.call_count,1)
            workflow=self._profile(grouped=True,creator=False)
            notifications.send_digest(workflow,self.user,[action],second,state='Open')
            self.assertEqual(send.call_count,1)

    def test_one_workflow_can_send_digest_and_immediate_for_different_states(self):
        source,task=self._source_and_task()
        workflow=self._profile(grouped=True)
        state=workflow.states[1]
        state.custom_email_settings_override=1
        state.custom_group_workflow_action_emails=0
        state.next_action_email_template='Dinext Workflow Correction'
        workflow.save(ignore_permissions=True)
        with patch.object(frappe,'enqueue'):
            frappe.set_user(task.approver)
            result=engine.cast_vote(task.name,transition_uuid=task.available_workflow_transitions[0].transition_uuid,
                comment='Mixed mode correction',request_id='email-mixed-mode')
        self.assertTrue(result['transitioned'],(result,frappe.flags.workflow_finalization_errors))
        frappe.set_user('Administrator')
        closed=frappe.db.get_value('Workflow Task',{'reference_name':source.name,'workflow_state':'Closed','approver':self.user,'status':'Working'},'name')
        other,open_task=self._source_and_task()
        action=frappe.get_doc('Workflow Action',frappe.db.get_value('Workflow Action',{'custom_workflow_task':open_task.name},'name'))
        with patch.object(notifications,'_sendmail_for_user') as send,patch.object(notifications,'_queued_delivery',return_value=False):
            notifications.send_immediate_notification(closed)
            notifications.send_digest(workflow,self.user,[action],datetime(2039,1,3,5,tzinfo=timezone.utc),state='Open')
            self.assertEqual(send.call_count,2)
            self.assertIn('Mixed mode correction',send.call_args_list[0].kwargs['args']['message'])
            self.assertIn('Open',send.call_args_list[1].kwargs['subject'])

    def test_transaction_rollback_drops_pending_email_dispatch(self):
        self._profile()
        with patch('frappe.utils.background_jobs.get_queue') as get_queue, patch.object(notifications,'_sendmail_for_user') as send:
            with patch.dict(frappe.flags,{'in_test':False}):
                source=frappe.get_doc({'doctype':'Issue','subject':'Rollback state email','status':'Open'}).insert(ignore_permissions=True)
                name=source.name
                send.assert_not_called()
                frappe.db.rollback()
                frappe.db.after_commit.run()
            send.assert_not_called()
            self.assertFalse(frappe.db.exists('Email Queue',{'reference_name':name}))
            mail_jobs=[call for call in get_queue.return_value.enqueue_call.call_args_list if 'send_immediate_notification' in repr(call)]
            self.assertEqual(mail_jobs,[])

    def test_domain_cascade_records_its_own_reason(self):
        source,task=self._source_and_task()
        engine.apply_domain_transition('Issue',source.name,'Closed',reason='Cascade from parent test',actor=self.user)
        task_name=frappe.db.get_value('Workflow Task',{'reference_name':source.name,'workflow_state':'Closed','status':'Working'},'name')
        manifest=json.loads(frappe.db.get_value('Workflow Task',task_name,'round_manifest'))
        self.assertEqual(manifest['entry_context']['kind'],'domain')
        self.assertEqual(manifest['entry_context']['comments'][0]['text'],'Cascade from parent test')
        self.assertTrue(manifest['entry_context']['comments'][0]['system'])

    def _import_fixture(self, values):
        from frappe.modules.import_file import import_doc
        previous=frappe.flags.in_fixtures
        frappe.flags.in_fixtures=True
        try:return import_doc(values)
        finally:frappe.flags.in_fixtures=previous

    def test_fixture_import_preserves_profiles_and_custom_template(self):
        workflow=self._profile(grouped=True)
        workflow.custom_email_profile_version=1
        workflow.custom_group_send_times='09:00, 18:00'
        workflow.states[0].send_email=0
        workflow.states[1].custom_email_settings_override=1
        workflow.states[1].custom_group_workflow_action_emails=0
        workflow.save(ignore_permissions=True)
        incoming=workflow.as_dict()
        incoming.custom_group_send_times='08:00, 17:00'
        incoming.states[0].send_email=1
        incoming.states[1].custom_email_settings_override=0
        self._import_fixture(incoming)
        workflow.reload()
        self.assertEqual(workflow.custom_group_send_times,'09:00, 18:00')
        self.assertEqual(workflow.states[0].send_email,0)
        self.assertEqual(workflow.states[1].custom_email_settings_override,1)
        self.assertEqual(workflow.states[1].custom_group_workflow_action_emails,0)

    def test_fixture_import_preserves_custom_template(self):
        template=frappe.get_doc('Email Template','Dinext Workflow Correction')
        original=template.as_dict()
        try:
            template.subject='Preserve fixture customization'
            template.response_html='<p>My correction text</p>'
            template.save(ignore_permissions=True)
            self._import_fixture(original)
            template.reload()
            self.assertEqual(template.subject,'Preserve fixture customization')
            self.assertEqual(template.response_html,'<p>My correction text</p>')
        finally:frappe.db.set_value('Email Template',template.name,{k:original[k]for k in ['subject','response_html','response','use_html']})

    def test_forced_fixture_import_preserves_state_schedule_anchor(self):
        from frappe.modules.import_file import import_file_by_path

        workflow = self._profile(grouped=True)
        workflow.custom_email_profile_version = 1
        row = workflow.states[0]
        row.custom_email_settings_override = 1
        row.custom_group_workflow_action_emails = 1
        row.custom_group_interval_unit = "Days"
        row.custom_group_interval_value = 1
        row.custom_group_send_times = "09:15"
        workflow.save(ignore_permissions=True)
        anchor = datetime(2026, 1, 2, 9, 15)
        row.db_set("custom_group_schedule_anchor", anchor, update_modified=False)
        incoming = workflow.as_dict()
        incoming.states[0].custom_group_send_times = "08:00, 17:00"
        original_flag = frappe.flags.in_fixtures
        try:
            with TemporaryDirectory() as directory:
                path = Path(directory) / "workflow.json"
                path.write_text(frappe.as_json([incoming]))
                frappe.flags.in_fixtures = True
                for _ in range(2):
                    import_file_by_path(str(path), data_import=True, force=True, reset_permissions=True)
                    workflow.reload()
                    self.assertEqual(workflow.states[0].custom_group_send_times, "09:15")
                    self.assertEqual(workflow.states[0].custom_group_schedule_anchor, anchor)
        finally:
            frappe.flags.in_fixtures = original_flag

    def test_fixture_import_keeps_legacy_version_for_upgrade_and_suppresses_history(self):
        workflow=frappe.get_doc('Workflow','AFL Workflow')
        workflow.db_set('custom_email_profile_version',0,update_modified=False)
        source,task=self._source_and_task()
        action=notifications._workflow_action(task.name)
        task.db_set({'workflow':'AFL Workflow','workflow_state':'Rejected'},update_modified=False)
        fixture=workflow.as_dict();fixture.custom_email_profile_version=1
        self._import_fixture(fixture)
        self.assertEqual(frappe.db.get_value('Workflow',workflow.name,'custom_email_profile_version'),0)
        action.reload()
        self.assertEqual(action.custom_notification_suppressed,1)
        self.assertEqual(action.custom_notification_status,'Skipped')

    def test_configuration_rebuild_preserves_correction_context(self):
        source,task=self._source_and_task()
        frappe.set_user(self.user)
        result=engine.cast_vote(task.name,transition_uuid=task.available_workflow_transitions[0].transition_uuid,
            comment='Keep exact original correction',request_id='email-rebuild-context')
        self.assertTrue(result['transitioned'])
        frappe.set_user('Administrator')
        old=frappe.get_doc('Workflow Task',frappe.db.get_value('Workflow Task',{'reference_name':source.name,'workflow_state':'Closed','status':'Working'},'name'))
        expected=json.loads(old.round_manifest)['entry_context']
        workflow=frappe.get_doc('Workflow',self.workflow_name)
        workflow.transitions[1].custom_comment_is_required=1
        workflow.transitions[1].condition='doc.name != ""'
        workflow.save(ignore_permissions=True)
        source.reload();engine.reconcile_source(source)
        result=engine.rebuild_configuration_conflict(source,old.approval_round_id,'Changed correction route')
        self.assertTrue(result['new_tasks'])
        manifest=json.loads(frappe.db.get_value('Workflow Task',result['new_tasks'][0],'round_manifest'))
        self.assertEqual(manifest.get('entry_context'),expected)

    def test_reenabled_immediate_task_uses_delivery_key_for_queue_retry(self):
        source,task=self._source_and_task()
        self._profile()
        action=notifications._workflow_action(task.name)
        self.assertFalse(action.custom_delivery_key)
        with patch.object(notifications,'_sendmail_for_user') as send:
            notifications.send_immediate_notification(task.name)
            action.reload()
            self.assertTrue(action.custom_delivery_key)
            self.assertEqual(send.call_args.kwargs['message_id'],action.custom_delivery_key)
            frappe.get_doc({'doctype':'Email Queue','name':'_Test reenabled workflow queue',
                'message_id':action.custom_delivery_key+'@test.local','sender':'ikhmel@dinext.ru',
                'message':'Test queue idempotency','status':'Not Sent'}).db_insert()
            action.db_set('custom_notification_status','Failed',update_modified=False)
            notifications.send_immediate_notification(task.name)
            self.assertEqual(send.call_count,1)
            action.reload()
            self.assertEqual(action.custom_notification_status,'Enqueued')
