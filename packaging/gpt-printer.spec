Name:           gpt-printer
Version:        @VERSION@
Release:        1
Summary:        Print documents to ChatGPT Desktop
License:        MIT
URL:            https://github.com/alfanick/gpt-printer
BuildArch:      noarch
Requires:       gobject-introspection, systemd
Requires:       python3 >= 3.11, python3-gobject, python3-cairo, gtk4, gdk-pixbuf2, at-spi2-core, libglvnd-gles
Requires:       cups, cups-client, cups-filters, poppler-utils

%description
Choose a destination, preview the printed pages and attach a PDF
or PNG images using the signed-in desktop application.

%install
cd "%{project_root}"
bash packaging/install "%{buildroot}"

%post
/usr/share/gpt-printer/maintain configure

%preun
if [ "$1" -eq 0 ]; then
    /usr/share/gpt-printer/maintain remove
fi

%postun
if [ "$1" -eq 0 ] && [ -d /run/systemd/system ]; then
    systemctl daemon-reload || :
fi

%files
/usr/bin/gpt-printer
%attr(0700,root,root) /usr/lib/cups/backend/gpt-printer
/usr/lib/systemd/system/gpt-printer-configure.service
/usr/lib/systemd/system/gpt-printer-desktop.path
/usr/lib/systemd/system/gpt-printer-desktop.service
/usr/lib/systemd/user/gpt-printer-queue@.service
/usr/share/gpt-printer
%license /usr/share/licenses/gpt-printer/LICENSE
