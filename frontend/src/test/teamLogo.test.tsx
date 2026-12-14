import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { TeamLogo } from '../components/TeamLogo';

vi.mock(import('../components/teamLogoData'), async (importOriginal) => ({
  ...await importOriginal(),
  teamLogoAssets: {
    '../logos/LAR.png': '/test-assets/rams.png',
    '../logos/LAC.png': '/test-assets/chargers.png',
    '../logos/WAS.png': '/test-assets/commanders.png',
    '../logos/XXX.png': '/test-assets/unsupported.png',
  },
}));

it('renders distinct local Rams and Chargers images with accessible text labels', () => {
  render(
    <>
      <h2><TeamLogo team={{ code: 'LA', name: 'LA' }} /></h2>
      <h2><TeamLogo team={{ code: 'LAC', name: 'LAC' }} /></h2>
    </>,
  );

  const rams = screen.getByRole('heading', { name: 'Los Angeles Rams' });
  const chargers = screen.getByRole('heading', { name: 'Los Angeles Chargers' });
  expect(rams.querySelector('img')).toHaveAttribute('src', '/test-assets/rams.png');
  expect(chargers.querySelector('img')).toHaveAttribute('src', '/test-assets/chargers.png');
  expect(rams.querySelector('img')).toHaveAttribute('alt', '');
  expect(screen.queryByRole('img')).toBeNull();
});

it('selects the logo by abbreviation and preserves the supplied display name', () => {
  const { container } = render(<TeamLogo team={{ code: 'WAS', name: 'Washington' }} />);
  expect(screen.getByText('Washington')).toBeVisible();
  expect(container.querySelector('img')).toHaveAttribute('src', '/test-assets/commanders.png');
});

it('keeps names visible when logo assets are missing or the abbreviation is unknown', () => {
  const { container } = render(
    <>
      <TeamLogo team={{ code: 'JAX', name: 'JAX' }} />
      <TeamLogo team={{ code: 'XXX', name: 'Unknown Team' }} />
    </>,
  );
  expect(screen.getByText('Jacksonville Jaguars')).toBeVisible();
  expect(screen.getByText('Unknown Team')).toBeVisible();
  expect(container.querySelector('img')).toBeNull();
});

it('keeps the HTML team name after a failed load and can render a different team', () => {
  const { container, rerender } = render(<TeamLogo team={{ code: 'LA', name: 'LA' }} />);
  fireEvent.error(container.querySelector('img')!);
  expect(screen.getByText('Los Angeles Rams')).toBeVisible();
  expect(container.querySelector('img')).toBeNull();

  rerender(<TeamLogo team={{ code: 'LAC', name: 'LAC' }} />);
  expect(container.querySelector('img')).toHaveAttribute('src', '/test-assets/chargers.png');
});

it('keeps chart opponent labels in place when an SVG image fails', () => {
  const { container } = render(
    <svg><TeamLogo team={{ code: 'LA', name: 'LA' }} x={40} y={50} /></svg>,
  );
  const image = container.querySelector('image')!;
  expect(image).toHaveAttribute('href', '/test-assets/rams.png');
  expect(image).toHaveAttribute('x', '30');
  expect(image).toHaveAttribute('aria-hidden', 'true');
  fireEvent.error(image);
  expect(container.querySelector('image')).toBeNull();
  const label = screen.getByText('Rams');
  expect(label).toHaveAttribute('x', '40');
  expect(label).toHaveAttribute('y', '50');
});
