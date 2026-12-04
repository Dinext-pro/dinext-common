# Copyright (c) 2026, Dinext and contributors
# For license information, please see license.txt


def provision():
	from dinext_common.infosec.deletion import ensure_session_index
	from dinext_common.infosec.journal import ensure_storage
	from dinext_common.infosec.settings import ensure_roles
	from dinext_common.infosec.workspace import ensure_workspace

	ensure_session_index()
	ensure_roles()
	ensure_storage()
	ensure_workspace()


def after_request(request, response=None):
	from dinext_common.infosec import access_events, admin_events, auth_events, deletion, output_events, privacy_access

	try:
		auth_events.after_request(request, response)
	finally:
		try:
			privacy_access.after_request(request, response)
			access_events.after_request(request, response)
		finally:
			try:
				output_events.after_request(request, response)
				admin_events.failed_administration(request, response)
			finally:
				deletion.release_session_admission()
