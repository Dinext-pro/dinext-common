from dinext_common.infosec.workspace import execute_journal


def execute(filters=None):
	return execute_journal("application", filters)
