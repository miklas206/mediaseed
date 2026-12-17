/* Explicit confirmation covers only this converted copy and its listed torrents. */
window.MediaSeedCopyRemoval = {
  async open(job, refresh) {
    const dialog = element('dialog', undefined, 'media-conversion-dialog conversion-remove-dialog');

    const status = element('p', t('Checking copy, files and torrent client…'));
    status.setAttribute('role', 'status');
    const content = element('div'),
      close = MediaSeedConversionOptions.dialogHeader(dialog, 'Delete converted copy'),
      update = element('button', t('Refresh status'));
    update.type = 'button';
    let sending = false,
      timer;
    update.hidden = true;
    update.onclick = () => void poll();
    dialog.append(content, status, update);
    document.body.append(dialog);
    dialog.addEventListener(
      'close',
      () => {
        clearTimeout(timer);
        dialog.remove();
      },
      { once: true },
    );
    dialog.addEventListener('cancel', (event) => {
      if (sending) event.preventDefault();
    });
    dialog.showModal();
    function progress(result) {
      status.textContent = t(result.message);
      update.hidden = result.status === 'removed';
      if (result.status === 'removed') {
        close.textContent = t('Finished');
        clearTimeout(timer);
        void refresh();
      } else if (result.status === 'pending') {
        status.textContent +=
          ' ' +
          t('Awaiting confirmation for {count} torrents. Status updates automatically.', {
            count: result.remainingTorrents,
          });
        timer = setTimeout(poll, 2000);
      }
    }
    async function poll() {
      clearTimeout(timer);
      if (!dialog.open) return;
      update.disabled = true;
      try {
        const result = await api('conversions/' + job.id + '/copy');
        if (!dialog.open) return;
        if (['pending', 'removed'].includes(result.status)) progress(result);
        else {
          status.textContent = t(
            'Review the deletion again. Close this dialog and reopen Delete converted copy to continue.',
          );
          update.hidden = true;
        }
      } catch (error) {
        if (!dialog.open) return;
        status.textContent =
          t(error.message) +
          ' ' +
          t('You can check the status again. No additional removal request will be sent.');
        update.hidden = false;
      } finally {
        update.disabled = false;
      }
    }
    try {
      const plan = await api('conversions/' + job.id + '/copy');
      if (!dialog.open) return;
      if (['pending', 'removed'].includes(plan.status)) {
        progress(plan);
        return;
      }
      const torrents = plan.torrents || [];
      content.append(
        element('h3', plan.name),
        element(
          'p',
          t(
            'The converted copy and the files in its folder will be permanently deleted. History and source details are kept.',
          ),
        ),
      );
      if (torrents.length) {
        content.append(
          element(
            'p',
            t(
              'MediaSeed stops seeding and removes the following converted torrents from the client before deleting the files.',
            ),
          ),
        );
        const list = element('ul');
        for (const torrent of torrents) list.append(element('li', torrent.name));
        content.append(list);
      }
      content.append(
        element(
          'p',
          plan.originalRemoved
            ? t('The original has already been deleted. If you continue, neither copy will remain.')
            : t('This leaves the original and its seeding untouched.'),
          plan.originalRemoved ? 'error' : 'muted',
        ),
      );
      content.append(
        element('p', plan.folder, 'conversion-path'),
        element('p', t('{count} files', { count: plan.fileCount }) + ' · ' + bytes(plan.deleteBytes)),
      );
      const details = element('details');
      details.append(element('summary', t('Show files to delete')));
      const list = element('ul');
      for (const name of plan.files) list.append(element('li', name));
      if (plan.fileCount > plan.files.length)
        list.append(
          element('li', t('… and {count} more files', { count: plan.fileCount - plan.files.length })),
        );
      details.append(list);
      content.append(details);
      const form = element('form'),
        label = element('label', undefined, 'conversion-remove-confirm'),
        check = element('input');
      check.type = 'checkbox';
      check.required = true;
      const confirmation =
        (plan.originalRemoved
          ? t('I understand that both the original and the converted copy will be gone.')
          : t('Permanently delete the converted copy and files in its folder.')) +
        (torrents.length
          ? ' ' +
            t('I also want to stop seeding this copy and have checked the tracker seeding requirements.')
          : '');
      label.append(check, element('span', confirmation));
      const submit = element(
        'button',
        plan.resuming
          ? t('Resume deletion')
          : torrents.length
            ? t('Stop seeding and delete copy')
            : t('Delete copy and files'),
      );
      submit.type = 'submit';
      submit.className = 'danger';
      submit.disabled = true;
      check.onchange = () => {
        submit.disabled = !check.checked;
      };
      form.append(label, submit);
      content.append(form);
      status.textContent = plan.resuming
        ? t('A previous attempt was interrupted. Check the remaining files before continuing.')
        : t('This deletion cannot be undone.');
      form.onsubmit = async (event) => {
        event.preventDefault();
        if (!check.checked || sending) return;
        sending = true;
        submit.disabled = true;
        check.disabled = true;
        close.disabled = true;
        status.textContent = torrents.length
          ? t('Stopping seeding of the copy and waiting for the torrent client…')
          : t('Deleting the converted copy…');
        try {
          const result = await api('conversions/' + job.id + '/copy/remove', {
            confirmed: true,
            confirmation: plan.confirmation,
          });
          form.remove();
          progress(result);
          void refresh();
        } catch (error) {
          status.textContent = t(error.message) + ' ' + t('Check the status before trying again.');
          form.remove();
          update.hidden = false;
          void refresh();
        } finally {
          sending = false;
          close.disabled = false;
        }
      };
    } catch (error) {
      status.textContent = t(error.message);
    }
  },
};
